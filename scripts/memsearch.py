"""Optional FTS5 candidate filter. Markdown is always re-read before returning a hit."""
from contextlib import closing
import hashlib
import json
import re
import sys

from memcore import aligned, local_dir, parse_fm, redact, values


def expand(terms, groups):
    """One-hop expansion only. Preserve scoring per original term."""
    out = {t: [] for t in terms}
    for group in groups:
        words = list(dict.fromkeys(x.strip().casefold() for x in group))
        for term in terms:
            if term in words:
                out[term].extend(w for w in words if w != term and w not in out[term])
    return out


def token(pair):
    # Avoid storing raw snippets. The cache is still private, not encrypted.
    return hashlib.blake2s(pair.encode(), digest_size=6).hexdigest()


def probes(terms):
    pairs = set()
    for term in terms:
        if len(term) < 2:
            return set()
        pairs.add(term[:2])
        for run in re.findall(r"[\u3400-\u9fff]{3,}", term):
            pairs.update(run[i:i+2] for i in range(len(run)-1))
    return pairs


def candidates(kit, paths, index, terms, rules):
    pairs = probes(terms)
    if not pairs or len(pairs) > 128:
        return None
    try:
        import sqlite3
    except ImportError:
        print("SQLite 不可用，改用直接扫描", file=sys.stderr)
        return None
    try:
        cache = local_dir(kit) / "search-v1.sqlite3"
        if cache.is_symlink():
            raise OSError("cache link")
        with closing(sqlite3.connect(str(cache), timeout=0.2)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5("
                       "name UNINDEXED, stamp UNINDEXED, uid UNINDEXED, links UNINDEXED, "
                       "flag UNINDEXED, grams, detail=none, columnsize=0)")
            known = dict(db.execute("SELECT name,stamp FROM docs"))
            dirty = 0
            for name, path in paths.items():
                title, tail = index[name]
                stat = path.stat()
                stamp = str((stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns,
                             hashlib.sha256((title + tail).encode()).hexdigest()))
                if known.pop(name, None) == stamp:
                    continue
                dirty += 1
                raw = redact(path.read_text(encoding="utf-8-sig"))
                fm, _ = parse_fm(raw)
                flag = "invalid" if not aligned(fm, tail) else fm.get("type", "")
                text = "\n".join((path.stem, redact(title + tail), raw, *fm.values())).casefold()
                grams = " ".join(token(pair) for pair in {text[i:i+2] for i in range(len(text)-1)})
                db.execute("DELETE FROM docs WHERE name=?", (name,))
                db.execute("INSERT INTO docs VALUES(?,?,?,?,?,?)",
                           (name, stamp, fm.get("id", path.stem), json.dumps(values(fm, "related")), flag, grams))
            db.executemany("DELETE FROM docs WHERE name=?", [(n,) for n in known])
            expr = " OR ".join(token(p) for p in pairs)
            hits = {r[0] for r in db.execute("SELECT name FROM docs WHERE docs MATCH ?", (expr,))}
            metadata = list(db.execute("SELECT name,uid,links,flag FROM docs"))
            hits.update(n for n, _, _, f in metadata if f == "invalid" or (rules and f == "rule"))
            related = {x for n, _, refs, _ in metadata if n in hits for x in json.loads(refs)}
            hits.update(n for n, uid, _, _ in metadata if uid in related)
            return hits, dirty
    except (sqlite3.Error, OSError):
        print("FTS5 缓存不可用，改用直接扫描", file=sys.stderr)
        return None
