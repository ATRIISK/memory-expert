#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
deploy.py — 把本 skill 同步到各 harness 的安装目录（默认只检查，不写入）

用法:
    python deploy.py                # 只检查：列出每处安装目录的版本与落后项（默认 dry-run）
    python deploy.py --apply        # 实际写入落后的文件
    python deploy.py --target <目录> [--target ...]   # 追加额外目标（可多次）
    python deploy.py --json         # 机器可读

背景:
    各 harness（WorkBuddy / Claude Code / Qoder / Codex …）的 skill 目录彼此独立，
    skill 本体不会自动更新——改完源仓库必须显式分发，否则各处行为不一致
    （例如旧副本没有 memfind.py，那边的检索能力就是缺的）。
    注意：这只影响"工具代码"，不影响记忆数据。记忆数据只要都指向同一个 L2 就天然一致。

同步范围: SKILL.md + references/*.md + scripts/{init_memory,memcheck,memfind,selftest}.py
不动的:  目标目录里的 MEMORY-REPORT.md、__pycache__ 等本地产物

退出码: --check 模式下全部一致返回 0，有落后返回 1。
"""
import hashlib
import json
import os
import shutil
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser("~")

# 常见安装位；不存在的会被跳过（不会创建）
DEFAULT_TARGETS = [
    os.path.join(HOME, ".workbuddy", "skills", "memory-expert"),
    os.path.join(HOME, ".claude", "skills", "memory-expert"),
    os.path.join(HOME, ".qoder-cn", "skills", "memory-expert"),
    os.path.join(HOME, ".qoder", "skills", "memory-expert"),
    os.path.join(HOME, ".trae", "skills", "memory-expert"),
    os.path.join(HOME, ".cursor", "skills", "memory-expert"),
    os.path.join(HOME, ".agents", "skills", "memory-expert"),
    os.path.join(HOME, ".codex", "skills", "memory-expert"),
]
SCRIPTS = ["init_memory.py", "memcheck.py", "memfind.py", "selftest.py", "deploy.py"]


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:8]


def syncable():
    """需要分发的文件相对路径列表。"""
    out = ["SKILL.md"]
    for n in ("README.md", "LICENSE"):
        if os.path.exists(os.path.join(SKILL_DIR, n)):
            out.append(n)
    ref = os.path.join(SKILL_DIR, "references")
    if os.path.isdir(ref):
        out += [f"references/{n}" for n in sorted(os.listdir(ref))
                if n.endswith(".md") and os.path.isfile(os.path.join(ref, n))]
    out += [f"scripts/{n}" for n in SCRIPTS
            if os.path.exists(os.path.join(SKILL_DIR, "scripts", n))]
    return out


def rel_label(p):
    """家目录显示成 ~，其余原样。"""
    try:
        if os.path.normcase(p).startswith(os.path.normcase(HOME)):
            return "~" + p[len(HOME):].replace("\\", "/")
    except Exception:
        pass
    return p.replace("\\", "/")


def main():
    args = sys.argv[1:]
    apply_mode = "--apply" in args
    as_json = "--json" in args

    targets = []
    i = 0
    while i < len(args):
        if args[i] == "--target" and i + 1 < len(args):
            targets.append(os.path.abspath(os.path.expanduser(args[i + 1])))
            i += 2
            continue
        i += 1
    for t in DEFAULT_TARGETS:
        if os.path.isdir(t) and t not in targets:
            targets.append(t)

    if not targets:
        print("没找到任何安装目录。用 --target <目录> 指定。")
        return 1

    files = syncable()
    report = []
    for t in targets:
        missing, stale, same = [], [], []
        for rel in files:
            src = os.path.join(SKILL_DIR, rel)
            dst = os.path.join(t, rel)
            if not os.path.exists(dst):
                missing.append(rel)
            elif sha(src) != sha(dst):
                stale.append(rel)
            else:
                same.append(rel)
        # 目标多出 memfind/handoff 之类说明它已经是新版
        report.append({"target": t, "label": rel_label(t), "missing": missing,
                       "stale": stale, "same": len(same), "ok": not missing and not stale})

    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"源: {SKILL_DIR}（{len(files)} 个文件）\n")
        for r in report:
            flag = "一致" if r["ok"] else "落后"
            print(f"[{flag}] {r['label']}")
            if r["missing"]:
                print(f"        缺 {len(r['missing'])} 个: {', '.join(r['missing'][:6])}"
                      + ("…" if len(r["missing"]) > 6 else ""))
            if r["stale"]:
                print(f"        旧 {len(r['stale'])} 个: {', '.join(r['stale'][:6])}"
                      + ("…" if len(r["stale"]) > 6 else ""))
        lag = [r for r in report if not r["ok"]]
        print(f"\n{len(report) - len(lag)}/{len(report)} 处一致"
              + (f"，{len(lag)} 处落后" if lag else ""))
        if lag and not apply_mode:
            print("加 --apply 同步（只覆盖 SKILL.md / references / scripts，不碰目标里的报告与缓存）")

    if not apply_mode:
        return 0 if all(r["ok"] for r in report) else 1

    print("\n开始同步：")
    written = 0
    for r in report:
        if r["ok"]:
            continue
        for rel in r["missing"] + r["stale"]:
            src = os.path.join(SKILL_DIR, rel)
            dst = os.path.join(r["target"], rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            written += 1
            print(f"  {r['label']} ← {rel}")
    print(f"\n写入 {written} 个文件。重跑 --check 复核。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
