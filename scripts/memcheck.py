#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查项目记忆。默认只在通过校验且无资产异常时更新可信基线。"""
import argparse
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path
from memcore import (LABELS, START, END, REQUIRED, render, aligned, atomic, authorize, cli, entries, is_daily_log,
                     load_config, locate, locked, parse_fm, parse_index_lines, redact, resolve_path, valid_date)
import json
import os
import re
import sys
import datetime
import hashlib
from collections import defaultdict

SHRINK_RATIO = 0.5         # 字数跌去一半以上视为疑似截断/覆盖
MANIFEST_MIN_SIZE = 200    # 小于此字数的文件不做缩水判定（模板片段天然短）
LONG_LIMIT = 8000          # L2 单条目上限
L3_LIMIT = 2000            # L3 指针文件上限
STALE_DAYS = 30            # 过期复核天数
CANDIDATE_STALE_DAYS = 7   # candidate 超过 7 天未复核转正/撤销，避免积压
TYPE_VALUES = {"fact", "decision", "progress", "rule", "procedure"}

# 关键数字一致性正则（按项目自定义，追加到 memory_paths.json 的 num_patterns）
# 格式: [标签, 正则]，正则含至少一个捕获组；每个文件取首次匹配值（约定"现状置顶，首次即最新"）
DEFAULT_NUM_PATTERNS = []

findings = {"ERROR": [], "WARN": [], "INFO": []}
def add(level, section, text):
    findings[level].append((section, text))

@lru_cache(maxsize=None)
def read(p):
    """每文件只读一次（本次运行内缓存），重复扫描零 IO。"""
    return Path(p).read_text(encoding="utf-8-sig")


@lru_cache(maxsize=None)
def parsed(p):
    return parse_fm(read(p))


def collect_md(d, recursive=False):
    out = []
    if not os.path.isdir(d):
        return out
    if recursive:
        for root, _, names in os.walk(d):
            for n in names:
                if n.endswith(".md"):
                    out.append(os.path.join(root, n))
    else:
        for name in sorted(os.listdir(d)):
            if name.endswith(".md") and os.path.isfile(os.path.join(d, name)):
                out.append(os.path.join(d, name))
    return out

def rel(p):
    for label, base in BASES:
        if p == base or p.startswith(base + os.sep):
            return f"{label}/{Path(os.path.relpath(p, base)).as_posix()}"
    return p

# ---------- 1. 规模 ----------
def check_size(files):
    rows = []
    for p in files:
        t = read(p)
        n = len(t)
        fm, _ = parsed(p)
        live = os.path.dirname(p) == P["l2"] and os.path.basename(p) not in ("MEMORY.md", "SCHEMA.md")
        if live and (6000 if p.endswith("-ledger.md") else 4000) < n <= LONG_LIMIT:
            add("INFO", "容量", f"{rel(p)} 已有 {n} 字，可按主题拆分")
        if n > LONG_LIMIT and live \
                and os.path.basename(os.path.dirname(p)) != "archive" \
                and fm.get("status") != "historical" and not is_daily_log(os.path.basename(p)):
            add("WARN", "超长", f"{rel(p)} = {n} 字 > {LONG_LIMIT}（L2 条目，需拆 snapshot/ledger/archive 三段）")
        elif n > LONG_LIMIT and not p.startswith(P["l2"]):
            add("INFO", "超长", f"{rel(p)} = {n} 字（L1 交付文档/日志，不建议拆；可在文首加按节导航）")
        rows.append((rel(p), n))
    return rows

# ---------- 2. 索引对齐 ----------
def check_index():
    index = os.path.join(P["l2"], "MEMORY.md")
    if not os.path.exists(index):
        add("ERROR", "索引对齐", "L2 索引 MEMORY.md 不存在")
        return []
    text = read(index)
    rows = parse_index_lines(text)
    actual = {p.name: parsed(str(p))[0] for p in entries(P["l2"])}
    linked = set()
    ids = set()
    for name, fm in actual.items():
        uid = fm.get("id", Path(name).stem)
        if not uid or uid in ids:
            add("ERROR", "索引对齐", f"空或重复 ID: {uid}")
        ids.add(uid)
    for title, name, tail in rows:
        if name in linked:
            add("ERROR", "索引对齐", f"重复索引: {name}")
        linked.add(name)
        if name not in actual:
            add("ERROR", "索引对齐", f"死链或非法路径: {name}")
            continue
        if not aligned(actual[name], tail):
            add("ERROR", "索引对齐", f"{name} 状态或日期与条目不一致")
    for name in sorted(set(actual) - linked):
        add("ERROR", "索引对齐", f"孤条目: {name}")
    if START in text or END in text:
        try:
            if render(Path(P["l2"]), text, actual) != text:
                add("ERROR", "索引对齐", "自动索引已变化，请预览 memory.py index")
        except ValueError as e:
            add("ERROR", "索引对齐", str(e))
    return rows

# ---------- 3. 字段完备性 ----------
def check_schema(files):
    for p in files:
        base = os.path.basename(p)
        if base == "MEMORY.md" or base == "SCHEMA.md" or is_daily_log(base):
            continue
        if os.path.basename(os.path.dirname(p)) == "archive":
            continue
        fm, _ = parsed(p)
        if "owner" in fm and not fm.get("owner"):
            add("WARN", "写权分区", f"{base}: owner 字段为空")
        missing = [k for k in REQUIRED if not fm.get(k) or fm.get(k) in ("[]", "null")]
        if missing:
            add("ERROR", "字段完备", f"{base}: 缺 {', '.join(missing)}")
        st = fm.get("status")
        if st and st not in LABELS:
            add("ERROR", "字段完备", f"{base}: status='{st}' 非法（应为 candidate/active/historical/revoked）")
        ty = fm.get("type")
        if ty and ty not in TYPE_VALUES:
            add("ERROR", "字段完备", f"{base}: type='{ty}' 非 v1 枚举（fact/decision/progress/rule/procedure）")

def check_archives(archives):
    index = os.path.join(P["l2"], "MEMORY.md")
    idx_text = read(index) if os.path.exists(index) else ""
    for p in archives:
        base = os.path.basename(p)
        fm, _ = parsed(p)
        if fm.get("status") not in ("historical", "revoked"):
            add("WARN", "归档规范", f"archive/{base}: status 应为 historical/revoked，实为 '{fm.get('status')}'")
        if f"]({base})" in idx_text:
            add("WARN", "归档规范", f"archive/{base}: 被索引引用（归档不应出现在索引里）")

# ---------- 4. 关键数字一致性 ----------
def check_numbers(files):
    patterns = []
    for pat in P.get("num_patterns", DEFAULT_NUM_PATTERNS):
        if isinstance(pat, (list, tuple)) and len(pat) == 2:
            patterns.append(tuple(pat))
    if not patterns:
        return {}
    table = defaultdict(dict)
    for p in files:
        base = os.path.basename(p)
        if is_daily_log(base) or os.path.basename(os.path.dirname(p)) == "archive" \
                or base in ("MEMORY.md", "SCHEMA.md") or parsed(p)[0].get("status", "active") != "active":
            continue
        t = read(p)
        for label, pat in patterns:
            try:
                for m in re.finditer(pat, t):
                    groups = [g for g in m.groups() if g]
                    if groups:
                        table[label][rel(p)] = groups[0]
                        break
            except re.error as e:
                add("ERROR", "数字一致", f"num_patterns 中 '{label}' 正则非法: {e}")
                return table
    for label, per_file in sorted(table.items()):
        vals = set(per_file.values())
        if len(vals) > 1:
            detail = "; ".join(f"{f}={v}" for f, v in sorted(per_file.items()))
            add("WARN", "数字一致", f"{label} 存在多个取值 -> {detail}")
    return table

# ---------- 5. 过期与复核缺口 ----------
def check_staleness(files):
    today = datetime.date.today()
    for p in files:
        base = os.path.basename(p)
        if base in ("MEMORY.md", "SCHEMA.md") or is_daily_log(base):
            continue
        if os.path.basename(os.path.dirname(p)) == "archive":
            continue
        fm, body = parsed(p)
        for key in ("updated", "verified_at", "created"):
            if key in fm and not valid_date(fm[key]):
                add("ERROR", "日期", f"{base} 的 {key} 不是有效的 YYYY-MM-DD")
        if fm.get("status") in ("historical", "revoked"):
            continue
        date = fm.get("verified_at") or fm.get("updated", "")
        d = datetime.date.fromisoformat(date) if valid_date(date) else None
        if fm.get("type") in ("fact", "progress") and d and (today - d).days > STALE_DAYS:
            add("WARN", "过期复核", f"{base}: 复核参考日 {d}，已 {(today - d).days} 天")
        if fm.get("status") == "candidate" and d and (today - d).days > CANDIDATE_STALE_DAYS:
            add("WARN", "candidate 积压", f"{base}: status=candidate 已 {CANDIDATE_STALE_DAYS} 天未复核"
                                         f"（复核后改 active，或撤销/归档；借鉴 agent-memory 晋升制，候选不该长期滞留）")
        if re.search(r"(挂起|待办|待确认|待拍板|待.*到位)", body) and not fm.get("revisit_when"):
            add("WARN", "过期复核", f"{base}: 含待办/挂起事项但无 revisit_when 字段（无法自动提醒复核）")
        if "revisit_when" in fm and not fm.get("revisit_when"):
            add("INFO", "过期复核", f"{base}: revisit_when 为空，等同无复核条件")

# ---------- 5.5 重复主题检测（借鉴 memory-health） ----------
DUP_SIM_THRESHOLD = 0.8   # description 相似度阈值（difflib ratio）
DUP_MAX_REPORT = 20       # 相似对报告上限：模板化 description 会产生 O(n²) 噪音，只报前 N 对 + 统计

def check_duplicates(files):
    """跨条目 description 查重 + 跨台账行查重：同一结论写两处是记忆腐化最常见形态。"""
    import difflib
    by_scope = defaultdict(list)
    ledger_rows = defaultdict(list)  # ledger 文件 -> [(行内容, 行号)]
    for p in files:
        base = os.path.basename(p)
        if base in ("MEMORY.md", "SCHEMA.md") or is_daily_log(base):
            continue
        if os.path.basename(os.path.dirname(p)) == "archive":
            continue  # 归档原文与主文件天然重复，不查
        fm, body = parsed(p)
        if fm.get("status") != "active":
            continue
        if base.endswith("-ledger.md"):
            lines = read(p).count("\n") - body.count("\n")
            for i, ln in enumerate(body.splitlines(), lines+1):
                s = ln.strip()
                if s and not s.startswith("#") and not s.startswith(">") and not s.startswith("|--") \
                        and not s.startswith("---") and not s.startswith("```"):
                    ledger_rows[base].append((re.sub(r"[\s\|]", "", s)[:80], i))
            continue
        d = fm.get("description", "")
        if d:
            by_scope[fm.get("scope", "")].append((base, d))
    pairs = []
    for scope, items in by_scope.items():
        if len(items) > 60:
            # 粗筛：任意 3-gram 重叠才进入精算
            grams = defaultdict(set)
            for idx, (base, d) in enumerate(items):
                for k in range(len(d) - 2):
                    grams[d[k:k+3]].add(idx)
            cand = set()
            for s, idxs in grams.items():
                il = sorted(idxs)
                for a in range(len(il)):
                    for b in range(a + 1, len(il)):
                        cand.add((il[a], il[b]))
            for a, b in cand:
                ratio = difflib.SequenceMatcher(None, items[a][1], items[b][1]).ratio()
                if ratio >= DUP_SIM_THRESHOLD:
                    pairs.append((scope, items[a], items[b], ratio))
        else:
            for a in range(len(items)):
                for b in range(a + 1, len(items)):
                    ratio = difflib.SequenceMatcher(None, items[a][1], items[b][1]).ratio()
                    if ratio >= DUP_SIM_THRESHOLD:
                        pairs.append((scope, items[a], items[b], ratio))
    # 完全同文（ratio=1.0）是真重复，全部列出不受上限限制；其余按相似度降序截断
    exact = [p for p in pairs if p[3] >= 0.999]
    fuzzy = sorted([p for p in pairs if p[3] < 0.999], key=lambda x: -x[3])
    for scope, (f1, _), (f2, _), ratio in exact:
        add("WARN", "重复主题", f"{f1} 与 {f2}（{scope}）description 完全相同（真重复：同一结论两处维护，必须合并或一处留指针）")
    for scope, (f1, _), (f2, _), ratio in fuzzy[:DUP_MAX_REPORT]:
        add("WARN", "重复主题", f"{f1} 与 {f2}（{scope}）description 相似度 {ratio:.0%}（疑似同一主题两处维护，应合并或一处留指针）")
    if len(fuzzy) > DUP_MAX_REPORT:
        add("WARN", "重复主题", f"…另有 {len(fuzzy) - DUP_MAX_REPORT} 对相似未列出（多为模板化句式撞车：description 只差序号/日期。"
                                f"建议让 description 带上具体主题词，而不是调整阈值）")
    # 台账行完全相同（不同文件间的重复行）
    seen_rows = {}
    for fname, rows in sorted(ledger_rows.items()):
        for text, lineno in rows:
            if text in seen_rows:
                add("WARN", "重复主题", f"{fname}:{lineno} 与 {seen_rows[text]} 存在相同台账行（同一结论写两处，只应保留一处带出处）")
            else:
                seen_rows[text] = f"{fname}:{lineno}"

# ---------- 6. 敏感值线索（脱敏输出） ----------
SECRET_PATTERNS = [
    (r"password\s*[:=]\s*[\"']?(\S{6,})", "password 赋值"),
    (r"token\s*[:=]\s*[\"']?(\S{8,})", "token 赋值"),
    (r"(?:Bearer|Authorization)\s+([A-Za-z0-9_\-\.]{12,})", "鉴权凭据"),
]

def mask(v):
    return v[:2] + "*" * max(3, len(v) - 2)

def placeholder_like(tok):
    if any(c in tok for c in "<>*…"):
        return True
    if any("\u4e00" <= c <= "\u9fff" for c in tok):
        return True
    return tok.lower().startswith(("your", "xxx", "example", "***", "$", "{"))

def check_secrets(files):
    n = 0
    for p in files:
        for i, line in enumerate(read(p).splitlines(), 1):
            for pat, why in SECRET_PATTERNS:
                for v in re.findall(pat, line, re.I):
                    v = v.strip("\"'")
                    if placeholder_like(v) or v.lower() in ("password", "token"):
                        continue
                    if re.fullmatch(r"[A-Za-z0-9!@#$%^&*_\-\.]{8,}", v):
                        add("ERROR", "敏感值", f"{rel(p)}:{i} {why} 明文（值 {mask(v)}，建议改占位符并指向配置文件）")
                        n += 1
    if n == 0:
        add("INFO", "敏感值", "未发现明文口令/token（占位符与中文描述已排除）")

# ---------- 7. L3 派生层指针（轻量档无 L3 时跳过；跨应用支持多个 L3，每工具一个） ----------
def l3_label(d):
    """L3 展示标签：目录名是 memory 时带上父目录（wb/memory、codex/memory），避免多工具撞名。"""
    base = os.path.basename(os.path.normpath(d))
    if base == "memory":
        parent = os.path.basename(os.path.dirname(os.path.normpath(d)))
        return f"{parent}/{base}" if parent else base
    return base

def check_pointer():
    for l3_dir in P["l3"]:
        label = l3_label(l3_dir)
        p = os.path.join(l3_dir, "MEMORY.md")
        if not os.path.exists(p):
            add("ERROR", "派生层", f"[{label}] L3 MEMORY.md 不存在（派生层应有一个指针文件）")
            continue
        t = read(p)
        target = (Path(P["l2"]) / "MEMORY.md").resolve()
        paths = []
        for line in t.splitlines():
            if "MEMORY.md" not in line:
                continue
            refs = re.findall(r"\x60([^\x60]*?MEMORY\.md)\x60|\]\(([^)]+?MEMORY\.md)\)", line)
            paths.extend([a or b for a, b in refs] or re.findall(r"[^\s\x60()]+?MEMORY\.md", line))
        if (not paths or not target.is_file() or Path(p).resolve() == target
                or any(Path(resolve_path(ref, l3_dir)).resolve() != target for ref in paths)):
            add("ERROR", "派生层", f"[{label}] 缺少有效指针或指向其他索引")
        if parse_index_lines(t) or parsed(p)[0].get("status"):
            add("WARN", "派生层", f"[{label}] 疑似复制了索引或条目，请只留指针")
        if len(t) > L3_LIMIT:
            add("WARN", "派生层", f"[{label}] L3 MEMORY.md = {len(t)} 字——索引指针写不出这个量，"
                                  f"疑似在往 L3 堆条目内容（记忆主体只能进 L2），请压缩为纯指针")

def check_l1_lag(files):
    """L1 文档比最新记忆条目还新 → 很可能写完文档没同步记忆。
    纯靠自觉落盘时最常见的遗漏，除这项检查没有别的机器手段能发现。
    注意: L1 若刚被 git checkout，mtime 会集体变新而误报——故阈值默认 3 天并只报 WARN；
          在 memory_paths.json 里设 "l1_lag_days": 0 可关闭。"""
    lag_days = P.get("l1_lag_days", 3)
    if not P["l1"] or lag_days <= 0:
        return
    mem_dates = []
    for p in files:
        fm, _ = parsed(p)
        if fm.get("status") == "active" and valid_date(fm.get("updated", "")):
            mem_dates.append(datetime.date.fromisoformat(fm["updated"]))
    if not mem_dates:
        return
    newest_mem = max(mem_dates)
    l1_newest, l1_file = None, ""
    for d in P["l1"]:
        for p in collect_md(d, recursive=True):
            if is_daily_log(os.path.basename(p)):
                continue
            try:
                mt = datetime.date.fromtimestamp(os.path.getmtime(p))
            except OSError:
                continue
            if l1_newest is None or mt > l1_newest:
                l1_newest, l1_file = mt, p
    if l1_newest and (l1_newest - newest_mem).days > lag_days:
        add("WARN", "落盘落后",
            f"L1 的 {os.path.basename(l1_file)}（{l1_newest}）比最新记忆条目（{newest_mem}）"
            f"新 {(l1_newest - newest_mem).days} 天——确认是否写完文档忘了落记忆")

# ---------- 9. 资产完整性（跨工具/换机器的"静默丢失"探测） ----------
def check_integrity(all_files, previous, accept):
    cur = {}
    for p in all_files:
        key = rel(p)
        if key in cur:
            add("ERROR", "资产完整性", f"资产标签重复: {key}")
        t = read(p)
        cur[key] = dict(size=len(t), sha=hashlib.sha256(t.encode()).hexdigest()[:16])
    if previous is None:
        add("INFO", "资产完整性", "尚无可信基线")
        return cur, False
    try:
        data = json.loads(previous)
        files = data.get("files", data)
        old = {k.replace("\\", "/"): v for k, v in files.items()}
        if not old or not all(isinstance(v, dict) and isinstance(v.get("size"), int)
                              and isinstance(v.get("sha"), str) for v in old.values()):
            raise ValueError("资产记录不完整")
    except (ValueError, AttributeError) as e:
        add("ERROR", "资产完整性", f"基线损坏，请恢复原文件: {e}")
        return cur, True
    blocked = False
    for key in old.keys() - cur.keys():
        level = "ERROR" if key.startswith("L2/") and not is_daily_log(Path(key).name) else "WARN"
        add("INFO" if accept else level, "资产完整性", f"{key} 消失，请核实删除、改名或归档")
        blocked = True
    for key in old.keys() & cur.keys():
        before, now = old[key]["size"], cur[key]["size"]
        if before >= MANIFEST_MIN_SIZE and now < before * SHRINK_RATIO:
            add("INFO" if accept else "WARN", "资产完整性", f"{key} 字数 {before} → {now}，疑似截断")
            blocked = True
    return cur, blocked and not accept


# ---------- 报告 ----------
def build_report(size_rows, links, num_table, archives=None):
    lines = ["# 记忆体系一致性报告（memcheck）", "",
             f"{datetime.datetime.now():%Y-%m-%d %H:%M} · 扫描 {len(size_rows)} 个文件 · 索引 {len(links)} 条",
             "", "## 路径解析", "", f"- 基准目录 {P['base']}"]
    lines.extend(f"- {layer} → {folder}" for layer, folder in BASES)
    for level, items in findings.items():
        if items:
            lines.extend(["", f"## {level} ({len(items)})", ""])
            lines.extend(f"- **{section}** {detail}" for section, detail in items)
    if num_table:
        lines.extend(["", "## 关键数字", ""])
        for label, per_file in sorted(num_table.items()):
            lines.extend(f"- {label} · {name} = {value}" for name, value in sorted(per_file.items()))
    if size_rows:
        lines.extend(["", "## 文件规模（前 8）", ""])
        lines.extend(f"- {name} · {n} 字" for name, n in sorted(size_rows, key=lambda r: -r[1])[:8])
    if archives:
        lines.extend(["", "## 归档清单", ""])
        for path in archives:
            fm, _ = parsed(path)
            lines.append(f"- {Path(path).name} · {fm.get('status', '-')} · {fm.get('updated', '-')}")
    return "\n".join(lines) + "\n"


def main():
    global P, BASES, KIT_DIR
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("paths", "base", "actor", "report"):
        ap.add_argument("--" + name)
    for name in ("quiet", "strict", "no-manifest", "check-only", "accept-changes"):
        ap.add_argument("--" + name, action="store_true")
    args = ap.parse_args()
    if args.accept_changes and (args.no_manifest or args.check_only):
        ap.error("只读检查不可接受资产变化")
    config = locate(args.paths)
    KIT_DIR = config.parent
    manifest = KIT_DIR / "memory_manifest.json"
    P = load_config(config, args.base)
    write = not (args.no_manifest or args.check_only)
    modifying = write or (not args.check_only and not args.quiet)
    if modifying:
        authorize(P, args.actor)
    with locked(KIT_DIR) if modifying else nullcontext():
        previous = manifest.read_bytes() if manifest.exists() else None
        return scan(args, manifest, previous, write)


def scan(args, manifest, previous, write):
    global BASES
    archive_dir = os.path.join(P["l2"], "archive")
    BASES = [("L2", P["l2"])] + [(f"L3:{l3_label(d)}", d) for d in P["l3"]] \
        + [("L1", d) for d in P["l1"]]
    if not os.path.isdir(P["l2"]):
        add("ERROR", "路径", f"L2 目录不存在：{P['l2']}"
                             f"（换机器/换工具后路径失效？--base 与 MEMORY_BASE 传的是 memory-kit 目录本身，"
                             f"不是项目根；若配置里是旧的绝对路径，用 init_memory.py --upgrade --rel 迁移一次）")

    if Path(archive_dir).is_symlink() or Path(archive_dir).resolve().parent != Path(P["l2"]).resolve():
        raise ValueError("归档目录越界")
    l2_files = collect_md(P["l2"])
    archives = collect_md(archive_dir)
    l3_files = []
    for d in P["l3"]:
        for path in collect_md(d):
            name = os.path.basename(path)
            if name != "MEMORY.md" and not is_daily_log(name):
                add("WARN", "派生层", f"{rel(path)} 非指针或日期日志，请检查是否复制了 L2 条目")
            l3_files.append(path)
    l1_docs = []
    for d in P["l1"]:
        if not os.path.isdir(d):
            add("ERROR", "路径", f"L1 目录不存在: {d}")
        l1_docs += collect_md(d, recursive=True)
    all_files = l2_files + archives + l3_files + l1_docs

    if any(Path(f).is_symlink() for f in all_files):
        raise ValueError("扫描中存在文件链接，请核实边界")
    size_rows = check_size(all_files)
    links = check_index()
    check_schema(l2_files)
    check_archives(archives)
    num_table = check_numbers(all_files)
    check_staleness(l2_files)
    check_duplicates(l2_files + l3_files)
    check_l1_lag(l2_files)
    check_secrets(all_files)
    if P["l3"]:
        check_pointer()
    cur, blocked = check_integrity(all_files, previous, args.accept_changes)
    failed = bool(findings["ERROR"] or (args.strict and findings["WARN"]))
    out = Path(args.report) if args.report else KIT_DIR / "MEMORY-REPORT.md"
    if not args.quiet:
        report = redact(build_report(size_rows, links, num_table, archives))
        if args.check_only:
            print(report)
        else:
            protected = {Path(p).resolve() for p in all_files} | {manifest.resolve(), locate(args.paths)}
            if out.suffix.lower() != ".md" or out.resolve() in protected:
                raise ValueError("报告不能覆盖记忆资产")
            prev = out.read_bytes() if out.exists() else None
            if prev and not prev.decode("utf-8-sig").startswith("# 记忆体系一致性报告"):
                raise ValueError("拒绝覆盖非报告文件")
            atomic(out, report.encode(), prev)
    if write and not failed and not blocked:
        data = (json.dumps({"files": cur}, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
        if data != previous:
            atomic(manifest, data, previous)
    summary = " ".join(f"{k}={len(v)}" for k, v in findings.items())
    print(summary + (" [strict]" if args.strict else "") +
          (" [基线保留]" if blocked or failed else "") +
          (f" -> {out}" if not args.quiet and not args.check_only else ""))
    return int(failed or blocked)


if __name__ == "__main__":
    sys.exit(cli(main))
