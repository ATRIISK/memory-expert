#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
memfind.py — L2 记忆的关键词加权检索（纯 stdlib，零依赖）

用法:
    python memfind.py 关键词 [关键词...]      # 多词按"或"命中，按相关度排序
    python memfind.py "防超卖" --limit 3
    python memfind.py JDK --all               # 连 archive/ 一起搜
    python memfind.py 部署 --json             # 机器可读输出
    python memfind.py --list                  # 只列索引概览（不检索）

定位: 解决"条目一多、索引全读又太长"的取用问题。不替代向量检索——它是
      「按词命中 + 位置加权」的粗排，命中后回到原文阅读，不做语义改写。
权重: 文件名/name 命中 ×5，description 命中 ×3，正文命中 ×1，再按正文长度归一，
      避免长条目靠篇幅占优。
退出码: 有命中返回 0，无命中返回 1。
"""
import json
import os
import re
import sys
import math

KIT_DIR = os.path.dirname(os.path.abspath(__file__))
PATHS_FILE = os.path.join(KIT_DIR, "memory_paths.json")


def read(p):
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read()


def resolve_path(p, base):
    if not p:
        return p
    p = os.path.expandvars(os.path.expanduser(str(p)))
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))


def load_paths():
    if "--paths" in sys.argv:
        pf = sys.argv[sys.argv.index("--paths") + 1]
    elif os.path.exists(PATHS_FILE):
        pf = PATHS_FILE
    else:
        print("错误：未找到 memory_paths.json（先用 init_memory.py 初始化，或 --paths 指定）")
        sys.exit(2)
    cfg = json.loads(read(pf))
    if not cfg.get("l2"):
        print("错误：memory_paths.json 缺少 l2 键")
        sys.exit(2)
    if "--base" in sys.argv:
        raw = sys.argv[sys.argv.index("--base") + 1]
        base = os.path.abspath(os.path.expanduser(os.path.expandvars(raw)))
    elif os.environ.get("MEMORY_BASE"):
        base = os.path.abspath(os.path.expanduser(os.environ["MEMORY_BASE"]))
    elif cfg.get("base"):
        base = resolve_path(cfg["base"], KIT_DIR)
    else:
        base = KIT_DIR
    return {"l2": resolve_path(cfg["l2"], base), "base": base}


def parse_fm(text):
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    fm = {}
    for line in text[3:end].splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent > 0 or line.lstrip().startswith("- ") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm, text[end + 4:]


def collect(d, recursive=False):
    out = []
    if not os.path.isdir(d):
        return out
    if recursive:
        for root, _, names in os.walk(d):
            for n in sorted(names):
                if n.endswith(".md"):
                    out.append(os.path.join(root, n))
    else:
        for n in sorted(os.listdir(d)):
            if n.endswith(".md") and os.path.isfile(os.path.join(d, n)):
                out.append(os.path.join(d, n))
    return out


def is_daily(name):
    return bool(re.match(r"\d{4}-\d{2}-\d{2}\.md$", name))


def index_rows(l2):
    """读索引行，用于 --list 与结果补充状态。"""
    out = []
    p = os.path.join(l2, "MEMORY.md")
    if not os.path.exists(p):
        return out
    for line in read(p).splitlines():
        if line.lstrip().startswith(">"):
            continue
        m = re.match(r"- \[(.+?)\]\((.+?\.md)\)(.*)$", line)
        if m:
            out.append((m.group(1), m.group(2), m.group(3).strip()))
    return out


def snippet(body, terms, width=88):
    """摘录首选"全部关键词命中"的行，退化为任一命中行，再退化为首个正文行。"""
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    for want_all in (True, False):
        for ln in lines:
            low = ln.lower()
            hit = all(t.lower() in low for t in terms) if want_all else any(t.lower() in low for t in terms)
            if hit:
                return (ln[:width] + "…") if len(ln) > width else ln
    for ln in lines:
        if not ln.startswith(("#", ">", "|", "---", "```")):
            return (ln[:width] + "…") if len(ln) > width else ln
    return ""


def score_file(path, terms):
    base = os.path.basename(path)
    text = read(path)
    fm, body = parse_fm(text)
    name = (fm.get("name") or base[:-3])
    desc = fm.get("description") or ""
    low_body = body.lower()
    total = 0.0
    hits = 0
    for t in terms:
        tl = t.lower()
        total += name.lower().count(tl) * 5
        total += desc.lower().count(tl) * 3
        n = low_body.count(tl)
        if n:
            hits += n
            total += n
    if total <= 0:
        return None
    # 按正文篇幅归一：长条目不该仅因篇幅占优，但也不能完全抹平命中次数
    norm = 1 + math.log10(1 + len(body) / 500.0)
    return {"path": path, "base": base, "score": total / norm, "hits": hits,
            "status": fm.get("status", "-"), "desc": desc, "type": fm.get("type", "-"),
            "scope": fm.get("scope", "-"), "snippet": snippet(body, terms)}


def main():
    flags = set(a for a in sys.argv[1:] if a.startswith("--"))
    # 清理被 --paths/--base 吞掉的取值
    cleaned = []
    skip = False
    for a in sys.argv[1:]:
        if skip:
            skip = False
            continue
        if a in ("--paths", "--base", "--limit"):
            skip = True
            continue
        if a.startswith("--"):
            continue
        cleaned.append(a)
    terms = cleaned

    P = load_paths()
    l2 = P["l2"]
    if not os.path.isdir(l2):
        print(f"错误：L2 目录不存在：{l2}（用 --base 或 MEMORY_BASE 覆盖锚点）")
        return 2

    if "--list" in flags:
        rows = index_rows(l2)
        print(f"# L2 索引：{len(rows)} 条（{l2}）\n")
        for title, f, tail in rows:
            print(f"- {title}  [{f}]  {tail}")
        return 0 if rows else 1

    if not terms:
        print(__doc__)
        return 2

    limit = 8
    if "--limit" in sys.argv:
        try:
            limit = int(sys.argv[sys.argv.index("--limit") + 1])
        except (ValueError, IndexError):
            pass

    files = [p for p in collect(l2)
             if os.path.basename(p) not in ("MEMORY.md", "SCHEMA.md") and not is_daily(os.path.basename(p))]
    archives = []
    if "--all" in flags:
        archives = collect(os.path.join(l2, "archive"))
        files += archives

    scored = []
    for p in files:
        r = score_file(p, terms)
        if r:
            scored.append(r)
    scored.sort(key=lambda x: -x["score"])
    top = scored[:limit]

    if "--json" in flags:
        print(json.dumps({"terms": terms, "total": len(scored),
                          "results": [{k: v for k, v in r.items() if k != "path"} for r in top]},
                         ensure_ascii=False, indent=2))
        return 0 if top else 1

    scope_note = f"L2 {len(files)} 个" + (f"（含归档 {len(archives)} 个）" if archives else "（未含归档，--all 可含）")
    print(f"{len(scored)} 条命中 · 扫描 {scope_note} · 关键词 {', '.join(terms)}\n")
    if not top:
        print("无命中。换个词试，或 --all 搜归档，或用 --list 看索引全貌。")
        return 1
    for i, r in enumerate(top, 1):
        print(f"{i}. [{r['score']:.1f}] {r['base']} ｜ {r['status']} · {r['type']} · {r['scope']}")
        if r["desc"]:
            print(f"   {r['desc']}")
        if r["snippet"]:
            print(f"   > {r['snippet']}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
