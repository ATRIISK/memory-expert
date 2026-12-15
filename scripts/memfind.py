"""Read the index first. Return only indexed, aligned active entries by default."""
import argparse
import json
import math
from pathlib import Path
import re
import sys
from memsearch import candidates, expand
from memcore import (LABELS, digest, aligned, cli, entries, index_file, load_config, locate, marker, parse_fm, redact,
                     parse_index_lines, values)


def positive(s):
    n = int(s)
    if n < 1:
        raise argparse.ArgumentTypeError("请输入正整数")
    return n


def rank(terms, fields, body, synonyms=None):
    parts = [(k, v.casefold(), w) for k, v, w in fields]
    parts.append(("正文", body.casefold(), 2))
    score, why, hits, offset = 0, set(), 0, None
    for term in terms:
        grams = {s[i:i+n] for s in re.findall(r"[\u3400-\u9fff]{3,}", term)
                 for n in (2, 3) for i in range(len(s)-n+1)}
        best = 0
        for key, text, weight in parts:
            found = [term] if term in text else [g for g in grams if g in text]
            if not found:
                continue
            ratio = 1 if found == [term] else 0.75 * len(found) / len(grams)
            best = max(best, weight * ratio)
            why.add(key)
            if key == "正文":
                hits += text.count(term)
                pos = min(text.index(g) for g in found)
                offset = pos if offset is None else min(pos, offset)
        for alias in (synonyms or {}).get(term, []):
            for key, text, weight in parts:
                if alias in text:
                    best = max(best, weight * 0.8)
                    why.add("同义词 " + alias)
                    if key == "正文" and offset is None:
                        offset = text.index(alias)
        score += best
    start = max(0, (offset or 0) - 30)
    return round(score, 3), sorted(why), hits, " ".join(body[start:start+100].split())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("terms", nargs="*")
    ap.add_argument("--paths")
    ap.add_argument("--base")
    ap.add_argument("--scope")
    ap.add_argument("--limit", type=positive, default=8)
    ap.add_argument("--budget", type=positive, help="结果估算 token 上限")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true")
    group.add_argument("--status", choices=LABELS)
    group.add_argument("--history", action="store_true")
    for flag in ("json", "explain", "list", "rules"):
        ap.add_argument("--" + flag, action="store_true")
    ap.add_argument("--cache", action="store_true", help="按需建立项目本地 FTS5 缓存")
    args = ap.parse_args(argv)
    config = locate(args.paths)
    cfg = load_config(config, args.base)
    root = Path(cfg["l2"])
    rows = parse_index_lines(index_file(root).read_text(encoding="utf-8-sig"))
    if args.list:
        rows = [(redact(t), n, redact(tail)) for t, n, tail in rows]
        if args.json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            for title, name, tail in rows:
                print(f"- {title} [{name}] {tail}")
        return 0 if rows else 1
    terms = list(dict.fromkeys(w.casefold() for s in args.terms for w in s.split()))
    synonyms = expand(terms, cfg.get("synonyms", []))
    if not terms and not args.rules:
        ap.error("请输入关键词，或使用 --rules / --list")
    wanted = set(LABELS) if args.all else ({"historical", "revoked"} if args.history else {args.status or "active"})
    index = {}
    for title, name, tail in rows:
        if name in index:
            raise ValueError("重复索引 " + name)
        index[name] = (title, tail)
    files = list(entries(root))
    if args.all or args.history:
        archive = root/"archive"
        if archive.resolve().parent != root.resolve() or archive.is_symlink():
            raise ValueError("归档目录越界")
        files.extend(entries(archive))
    allowed = {LABELS[status] for status in wanted}
    scored, linked = [], set()
    skipped = sorted(index.keys() - {p.name for p in files if p.parent == root})
    stats = {"engine": "scan", "read": 0}
    if args.cache and terms and wanted == {"active"}:
        paths = {p.name: p for p in files if marker(index.get(p.name, ("", ""))[1])[0] == LABELS["active"]}
        query = terms + [alias for group in synonyms.values() for alias in group]
        result = candidates(config.parent, paths, index, query, args.rules)
        if result is not None:
            names, refreshed = result
            stats.update(engine="fts5", refreshed=refreshed)
            files = [p for p in files if p.name not in paths or p.name in names]
    for path in files:
        archived = path.parent != root
        name = path.relative_to(root).as_posix()
        title, tail = index.get(name, ("", ""))
        if not archived and not marker(tail)[0]:
            skipped.append(name)
            continue
        if not archived and marker(tail)[0] not in allowed:
            continue
        stats["read"] += 1
        raw = path.read_bytes()
        fm, body = parse_fm(redact(raw.decode("utf-8-sig")))
        status = fm.get("status")
        if (not archived and not aligned(fm, tail)) or (archived and status not in ("historical", "revoked")):
            skipped.append(name)
            continue
        if status not in wanted:
            continue
        scope = fm.get("scope", "")
        rule = args.rules and fm.get("type") == "rule" and scope in ("project", "global", "process:collab")
        if not rule and args.scope and not (scope == args.scope or scope.startswith(args.scope + ".")):
            continue
        desc = fm.get("description", "")
        fields = [("名称", " ".join((path.stem, fm.get("name", ""), title)), 6),
                  ("别名", fm.get("aliases", ""), 6), ("标签", fm.get("tags", ""), 4),
                  ("摘要", desc + " " + re.split("[｜|]", redact(tail))[0], 5), ("范围", scope, 3)]
        score, why, hits, snippet = rank(terms, fields, body, synonyms)
        if rule:
            why.append("项目规则")
        if score or rule:
            linked.update(values(fm, "related"))
        row = dict(base=name, sha256=digest(raw), status=status, type=fm.get("type"), scope=scope, score=score,
                   hits=hits, desc=desc, snippet=snippet, verified_at=fm.get("verified_at"),
                   updated=fm.get("updated"), source=fm.get("source"))
        if args.explain:
            row["why"] = why
        scored.append((rule, fm.get("id", path.stem), row))
    found = []
    for rule, uid, row in scored:
        if uid in linked and not row["score"]:
            row["score"] = 0.01
            if args.explain:
                row["why"].append("关联条目")
        if rule or row["score"]:
            found.append((rule, row))
    found.sort(key=lambda item: (not item[0], -item[1]["score"], item[1]["base"]))
    top, used, omitted_rules = [], 0, []
    for rule, row in found:
        cost = math.ceil(len(json.dumps(row, ensure_ascii=False).encode()) / 3)
        if len(top) >= args.limit or (args.budget and used + cost > args.budget):
            if rule:
                omitted_rules.append(row["base"])
            continue
        top.append(row)
        used += cost
    if args.json:
        print(json.dumps(dict(terms=redact(" ".join(terms)).split(), search=stats, total=len(found), results=top, estimated_tokens=used,
                              omitted_rules=omitted_rules, invalid=skipped), ensure_ascii=False))
    else:
        if skipped:
            print("已隔离索引异常，请运行 check:", *skipped, file=sys.stderr)
        if omitted_rules:
            print("未加载规则:", *omitted_rules, file=sys.stderr)
        if args.explain:
            print(stats)
        print(f"{len(found)} 条命中，展示 {len(top)} 条")
        for row in top:
            print(row["base"], row["status"], row["desc"], *row.get("why", []))
            print(" >", row["snippet"])
    return 0 if top else 1


if __name__ == "__main__":
    sys.exit(cli(main))
