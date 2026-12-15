"""Create missing project files. Use --upgrade for tracked tools and configuration."""
import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys

from memcore import (CONFIG, VERSION, END, HERE, MODES, START, atomic, authorize, cli, digest,
                     load_config, locked, parse_fm, render)

TOOLS = ("memsearch.py", "memcore.py", "memcheck.py", "memfind.py", "memory.py")
# Last untracked distribution (e8b763a). Unknown legacy copies must be reviewed.
LEGACY = {
    "memcheck.py": "2b17a0e4fa4dea99fa0da0d625a42e385a8706c839057addd44204cb08522d3e",
    "memfind.py": "91e4d5755d535d9275997c474615ff7a324834307b2313491714d97699a5f6b3",
}
RULE = """---
name: 记忆与文档同步规范
description: 核准事实、同步索引与校验落盘
scope: project
type: rule
status: active
source: memory-expert/init_memory.py
updated: {date}
---
只记核实过且会复用的结论。先更新权威源，再改共享条目和索引。
变更决策保留旧记录，标明替代关系。口令、测试数据不入记忆。
工具只留入口。落盘后执行 memory.py check，处理错误和资产异常。
"""


def relative(p, base):
    try:
        return Path(os.path.relpath(p, base)).as_posix()
    except ValueError:
        return p.as_posix()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--l2", required=True, type=Path)
    ap.add_argument("--l1", type=Path)
    ap.add_argument("--l3", type=Path, action="append", default=[])
    ap.add_argument("--name", default="项目")
    ap.add_argument("--mode", choices=MODES)
    ap.add_argument("--primary")
    ap.add_argument("--actor")
    ap.add_argument("--rel", action="store_true", help="相对路径（默认），可迁移旧配置")
    ap.add_argument("--upgrade", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    root = args.l2.expanduser().resolve()
    kit = (root.parent if root.name == "memory" else root) / "memory-kit"
    config = kit / CONFIG
    index = root / "MEMORY.md"
    original = config.read_bytes() if config.exists() else None
    if original is not None:
        cfg = json.loads(original.decode("utf-8-sig"))
        if not isinstance(cfg, dict) or not isinstance(cfg.get("tools", {}), dict):
            ap.error("项目配置格式异常")
        current = load_config(config, str((kit / cfg.get("base", ".")).resolve()))
        if Path(current["l2"]).resolve() != root:
            ap.error("此工具目录属于另一项目")
        authorize(cfg, args.actor)
        if not args.upgrade:
            print("项目已初始化，未改动。补层或更新请使用 --upgrade")
            return 0
        if not index.is_file():
            ap.error("索引缺失，请从可信版本恢复")
    else:
        if index.exists() and not args.upgrade:
            ap.error("已有手工索引，请核查后用 --upgrade 接入")
        if not index.exists() and any(root.glob("*.md")):
            ap.error("目录中有未索引文档，请先核对")
        current = {"l1": [], "l3": []}
        cfg = {"name": args.name}
    cfg["mode"] = args.mode or cfg.get("mode", "single")
    if args.primary:
        cfg["primary"] = args.primary
    if cfg["mode"] == "primary-writer" and not cfg.get("primary"):
        ap.error("主写模式需指定 --primary")
    cfg.update(version=VERSION, base=".", l2=relative(root, kit))
    for key, new in (("l1", [args.l1] if args.l1 else []), ("l3", args.l3)):
        paths = list(dict.fromkeys(Path(p).expanduser().resolve() for p in current[key] + new))
        if paths:
            cfg[key] = [relative(p, kit) for p in paths]
        current[key] = paths
    layers = [root, *current["l1"], *current["l3"]]
    if any(root == p or p in root.parents or kit == p or kit in p.parents for p in current["l1"]):
        ap.error("L1 应指向独立文档目录，不能包含共享记忆或工具目录")
    if len(layers) != len(set(layers)) or kit in layers:
        ap.error("层目录或工具目录冲突")
    complex_mode = bool(current["l1"] or current["l3"] or cfg["mode"] != "single")
    changes = {}

    def plan(path, data, replace=False):
        before = path.read_bytes() if path.exists() else None
        if before is not None and not replace:
            return
        data = data if isinstance(data, bytes) else data.encode()
        if before != data:
            changes[path] = (before, data)

    if not index.exists():
        initial = {}
        if complex_mode:
            name = "keep-docs-in-sync.md"
            rule = RULE.format(date=datetime.date.today().isoformat())
            plan(root / name, rule)
            initial[name] = parse_fm(rule)[0]
        template = f"# {cfg['name']} 记忆索引\n\n只使用有效条目。手工说明写在自动区外。\n\n{START}\n{END}\n"
        plan(index, render(root, template, initial))
    if complex_mode:
        plan(kit / "HARNESS-POINTERS.md", f"共享记忆见 {relative(index, kit)}（相对于本文件），按索引按需读取。\n")
        for folder in current["l3"]:
            plan(folder / "MEMORY.md", "共享记忆见 " + chr(96) + relative(index, folder) + chr(96) + "。\n")
    tracked = cfg.setdefault("tools", {})
    for name in TOOLS:
        path = kit / name
        data = (HERE / name).read_bytes()
        raw = path.read_bytes() if path.exists() else None
        if raw is not None:
            known = {tracked.get(name), digest(data)}
            if original is not None and not tracked.get(name):
                known.add(LEGACY.get(name))
            if not {digest(raw), digest(raw.replace(b"\r\n", b"\n"))} & known:
                ap.error(f"{path} 未登记或已定制，保留原文件。请先比较差异，再迁移到独立目录")
        plan(path, data, True)
        if path in changes and changes[path][0] is not None and changes[path][0] != raw:
            ap.error("脚本刚被其他工具修改，请重新检查")
        tracked[name] = digest(data)
    plan(config, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", True)
    if config in changes and changes[config][0] != original:
        ap.error("配置刚被其他工具修改，请重新检查")
    print("复杂" if complex_mode else "简单", "·", kit)
    for path in changes:
        print("更新" if changes[path][0] is not None else "新增", path)
    if args.dry_run:
        return 0
    for path in [kit, *layers]:
        path.mkdir(parents=True, exist_ok=True)
    with locked(kit):
        done = []
        try:
            for path, (before, data) in changes.items():
                atomic(path, data, before)
                done.append(path)
            if changes:
                result = subprocess.call([sys.executable, "-B", "-X", "utf8", str(HERE / "memcheck.py"),
                                          "--paths", str(config), "--base", str(kit), "--strict", "--check-only", "--quiet"])
                if result:
                    raise ValueError("初始化或升级验收失败，回滚本次文件变更。请先只读检查原项目")
        except BaseException:
            for path in reversed(done):
                before, data = changes[path]
                if before is not None:
                    atomic(path, before, data)
                elif path.read_bytes() == data:
                    path.unlink()
            raise
    return 0


if __name__ == "__main__":
    sys.exit(cli(main))
