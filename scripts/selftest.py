#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
selftest.py — 一键自测：验证本 skill 的核心承诺是否仍然成立

用法:
    python selftest.py            # 在临时目录跑完全部用例，结束后自动清理
    python selftest.py -v         # 同时打印每条用例的原始输出

覆盖的承诺（改脚本后必须全绿再发布）:
    1. init 能建出完整骨架（索引/配置/L3 指针/接入片段）
    2. 首次校验 ERROR=0（基线干净）
    3. 复跑不产生假告警（基线可比对）
    4. --rel 写出的配置是相对路径，可随目录搬移
    5. 删条目能被抓出来（资产完整性 ERROR）
    6. 恢复后回到 ERROR=0
    7. 条目被截断会告警（字数跌超一半）
    8. --strict 会因 WARN 失败
    9. 整个项目目录搬走后校验仍通过（路径自动跟随）

退出码: 全部通过 0，有失败 1。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INIT = os.path.join(SKILL, "scripts", "init_memory.py")
VERBOSE = "-v" in sys.argv

results = []


def run(args, cwd):
    env = os.environ.copy()
    env.pop("MEMORY_BASE", None)
    r = subprocess.run([sys.executable, "-B", "-X", "utf8"] + args, cwd=cwd, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    if VERBOSE:
        print(f"    $ {' '.join(args)}\n      exit={r.returncode} :: {out.strip().splitlines()[-1] if out.strip() else ''}")
    return r.returncode, out


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("  PASS  " if cond else "  FAIL  ") + name)
    if not cond and detail:
        print("        ↳ " + detail.replace("\n", " ")[:300])


def main():
    root = tempfile.mkdtemp(prefix="memexpert-selftest-")
    proj = os.path.join(root, "proj")
    os.makedirs(os.path.join(proj, "docs"))
    print(f"自测目录: {root}\n")

    try:
        # 1. init
        code, out = run([INIT, "--l1", "./docs", "--l2", "./.memory",
                         "--l3", "./harness-a/memory", "--rel", "--name", "自测项目"], proj)
        kit = os.path.join(proj, ".memory", "memory-kit")
        need = [os.path.join(proj, ".memory", "MEMORY.md"),
                os.path.join(kit, "memory_paths.json"),
                os.path.join(kit, "HARNESS-POINTERS.md"),
                os.path.join(proj, "harness-a", "memory", "MEMORY.md")]
        check("1. init 建出完整骨架", code == 0 and all(os.path.exists(p) for p in need), out)

        # 2. 首次校验
        code, out = run([os.path.join(kit, "memcheck.py"), "--quiet"], proj)
        check("2. 首次校验 ERROR=0", code == 0 and "ERROR=0" in out, out)

        # 3. 复跑无假告警
        code, out = run([os.path.join(kit, "memcheck.py"), "--quiet"], proj)
        check("3. 复跑不产生假告警", code == 0 and "ERROR=0" in out and "WARN=0" in out, out)

        # 4. --rel 配置形态
        cfg = json.loads(open(os.path.join(kit, "memory_paths.json"), encoding="utf-8").read())
        check("4. --rel 写入相对路径（base='.'）",
              cfg.get("base") == "." and not os.path.isabs(cfg.get("l2", "")),
              json.dumps(cfg, ensure_ascii=False))

        # 5. 删条目
        target = os.path.join(proj, ".memory", "keep-docs-in-sync.md")
        backup = target + ".bak"
        shutil.move(target, backup)
        code, out = run([os.path.join(kit, "memcheck.py"), "--quiet"], proj)
        check("5. 删条目被抓出（ERROR）", code == 1 and "ERROR=0" not in out, out)

        # 6. 恢复
        shutil.move(backup, target)
        code, out = run([os.path.join(kit, "memcheck.py"), "--quiet"], proj)
        check("6. 恢复后回到 ERROR=0", code == 0 and "ERROR=0" in out, out)

        # 7 + 8. 截断 → WARN；strict → 失败
        full = open(target, encoding="utf-8").read()
        open(target, "w", encoding="utf-8").write("x" * 100)
        code_n, out_n = run([os.path.join(kit, "memcheck.py"), "--quiet"], proj)
        code_s, out_s = run([os.path.join(kit, "memcheck.py"), "--strict", "--quiet"], proj)
        check("7. 截断触发 WARN", "WARN=0" not in out_n, out_n)
        check("8. --strict 因 WARN 失败", code_s == 1, out_s)
        open(target, "w", encoding="utf-8").write(full)
        run([os.path.join(kit, "memcheck.py"), "--quiet"], proj)

        # 9. 整体搬移
        moved = os.path.join(root, "moved")
        shutil.copytree(proj, moved)
        code, out = run([os.path.join(moved, ".memory", "memory-kit", "memcheck.py"), "--quiet"], moved)
        check("9. 目录搬移后路径自动跟随", code == 0 and "ERROR=0" in out, out)

        # 附加：memfind 可检索
        find = os.path.join(kit, "memfind.py")
        if os.path.exists(find):
            fcode, fout = run([find, "落盘", "--limit", "3"], proj)
            check("附加. memfind 命中索引条目", fcode == 0 and ".md" in fout, fout)

        # 10. A fresh checkout must not look like new design work.
        doc = os.path.join(proj, "docs", "spec.md")
        with open(doc, "w", encoding="utf-8") as f:
            f.write("# 规格\n")
        check_cmd = [os.path.join(kit, "memcheck.py")]
        _, out = run(check_cmd + ["--check-only"], proj)
        check("10. L1 新内容触发复核提示", "落盘落后" in out, out)
        with open(doc, "a", encoding="utf-8") as f:
            f.write("内容\n")
        with open(target, "a", encoding="utf-8") as f:
            f.write("\n记录文档更新\n")
        run(check_cmd + ["--quiet"], proj)
        future = time.time() + 6 * 86400
        os.utime(doc, (future, future))
        code, out = run(check_cmd + ["--strict", "--check-only"], proj)
        check("11. 仅时间变化不触发落后", code == 0 and "落盘落后" not in out, out)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    passed, total = sum(results), len(results)
    print(f"\n{'=' * 40}\n{passed}/{total} 通过" + ("　全部通过" if passed == total else "　有失败，修完再发布"))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
