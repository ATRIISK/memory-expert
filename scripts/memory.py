"""Memory Expert. Read commands never initialize a project."""
import argparse
import difflib
import json
from pathlib import Path
import subprocess
import sys

from memcore import (HERE, VERSION, SECRET_RE, REQUIRED, local_dir, atomic, authorize, cli, digest, entries,
                     index_file, is_daily_log, load_config, locate, locked, parse_fm, redact, render)


def run(script, args):
    return subprocess.call([sys.executable, "-B", "-X", "utf8", str(HERE / (script + ".py")), *args])


def validate(config, args, strict=False):
    flags = ["--paths", str(config), "--quiet", "--check-only"]
    if strict:
        flags.append("--strict")
    if args.base:
        flags += ["--base", args.base]
    import memcheck
    if memcheck.main(flags):
        raise ValueError("检查未通过，请核对条目、索引及资产基线")


def save(args, config, root, index, old):
    path = root / args.name
    if (path.name != args.name or path.suffix != ".md" or path.name.lower() in ("memory.md", "schema.md")
            or path.is_symlink() or is_daily_log(path.name) or ":" in path.name):
        raise ValueError("需提供 L2 根目录内的条目文件名")
    before = path.read_bytes() if path.exists() else None
    expected = digest(before) if before is not None else "new"
    if not args.input:
        print(expected)
        return 0
    if expected != (args.expect or "new"):
        raise ValueError("请先读取当前摘要，文件已变更或缺少 --expect")
    data = Path(args.input).read_bytes()
    if SECRET_RE.search(data.decode()):
        raise ValueError("条目中含疑似敏感值，写入前请先清理")
    fm, _ = parse_fm(data.decode())
    if any(not fm.get(k) for k in REQUIRED):
        raise ValueError("缺少关键字段")
    print(path.name, expected, "→", digest(data))
    if not args.apply:
        return 0
    atomic(path, data, before)
    new = None
    try:
        new = render(root, old.decode()).encode()
        atomic(index, new, old)
        validate(config, args)
    except BaseException:
        if before is not None:
            atomic(path, before, data)
        elif path.read_bytes() == data:
            path.unlink()
        if new and index.read_bytes() == new:
            atomic(index, old, new)
        raise
    print("请运行 check 更新基线")
    return 0


def manage(op, args, config, cfg):
    root = Path(cfg["l2"])
    index = index_file(root)
    old = index.read_bytes()
    text = old.decode()
    if op == "save":
        return save(args, config, root, index, old)
    if op == "index":
        new = render(root, text)
        if new == text:
            return 0
        print(redact("".join(difflib.unified_diff(text.splitlines(True), new.splitlines(True),
                                           fromfile="MEMORY.md", tofile="proposed"))))
        if args.apply:
            atomic(index, new.encode(), old)
        return int(args.check)
    archive = root / "archive"
    if archive.is_symlink() or archive.resolve().parent != root.resolve():
        raise ValueError("归档目录越界")
    src, dst = (root, archive) if op == "archive" else (archive, root)
    if not args.name:
        if args.apply:
            raise ValueError("请指定文件名")
        for p in entries(src):
            fm, _ = parse_fm(p.read_text(encoding="utf-8-sig"))
            if fm.get("status") in ("historical", "revoked"):
                print(p.name, fm["status"])
        return 0
    path = src / args.name
    target = dst / args.name
    if (path.name != args.name or path not in entries(src) or target.exists()
            or target.is_symlink() or path.is_symlink()):
        raise ValueError("源文件无效或目标已存在")
    data = path.read_bytes()
    fm, _ = parse_fm(data.decode())
    if fm.get("status") not in ("historical", "revoked"):
        raise ValueError("仅可移动历史或撤销条目，先核准状态")
    render(root, text)
    print(op, path.name, digest(data))
    if not args.apply:
        return 0
    # Require a clean baseline, so a move cannot accept unrelated losses.
    validate(config, args, strict=True)
    manifest = config.parent / "memory_manifest.json"
    previous = manifest.read_bytes() if manifest.exists() else None
    key = "L2/" + ("archive/" if op == "restore" else "") + path.name
    moved = "L2/" + ("archive/" if op == "archive" else "") + path.name
    updated = None
    if previous:
        doc = json.loads(previous)
        records = {k.replace("\\", "/"): v for k, v in doc.get("files", doc).items()}
        doc["files"] = records
        records.pop(key, None)
        content = data.decode("utf-8-sig").replace("\r\n", "\n")
        records[moved] = dict(size=len(content), sha=digest(content.encode())[:16])
    dst.mkdir(exist_ok=True)
    atomic(target, data, None)
    replacement = None
    try:
        if path.read_bytes() != data:
            raise ValueError("条目已被其他工具修改")
        path.unlink()
        replacement = render(root, text).encode()
        atomic(index, replacement, old)
        if previous:
            idx = replacement.decode("utf-8-sig").replace("\r\n", "\n")
            records["L2/MEMORY.md"] = dict(size=len(idx), sha=digest(idx.encode())[:16])
            updated = (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
            atomic(manifest, updated, previous)
        validate(config, args, strict=True)
    except BaseException:
        if not path.exists():
            atomic(path, data, None)
        if replacement and index.read_bytes() == replacement:
            atomic(index, old, replacement)
        if updated and manifest.read_bytes() == updated:
            atomic(manifest, previous, updated)
        if target.read_bytes() == data and path.read_bytes() == data:
            target.unlink()
        raise
    print("请运行 check 更新基线")
    return 0


def main():
    commands = {"init": "init_memory",
                "upgrade": "init_memory", "deploy": "deploy"}
    head = argparse.ArgumentParser(description=__doc__)
    head.add_argument("--version", action="version", version=VERSION)
    head.add_argument("command", choices=[*commands, "check", "recall", "session-end", "pending", "detect", "index", "archive", "restore", "save"])
    op = head.parse_args(sys.argv[1:2]).command
    rest = sys.argv[2:]
    if op == "check":
        import memcheck
        return memcheck.main(rest)
    if op == "recall":
        import memfind
        return memfind.main(rest)
    if op in commands:
        if not (HERE / (commands[op] + ".py")).is_file():
            raise ValueError("此命令请从 Skill 安装目录执行")
        return run(commands[op], rest + (["--upgrade"] if op == "upgrade" else []))
    ap = argparse.ArgumentParser(prog="memory.py " + op)
    ap.add_argument("--paths")
    ap.add_argument("--base")
    ap.add_argument("--actor")
    if op == "pending":
        group = ap.add_mutually_exclusive_group()
        group.add_argument("--clear", action="store_true")
        group.add_argument("--hook", action="store_true", help="仅在有提醒时输出供 SessionStart 使用的上下文")
    elif op != "detect":
        group = ap.add_mutually_exclusive_group()
        group.add_argument("--apply", action="store_true")
        if op == "index":
            group.add_argument("--check", action="store_true")
            group.add_argument("--diff", action="store_true")
        elif op == "save":
            ap.add_argument("name")
            ap.add_argument("--input")
            ap.add_argument("--expect")
        else:
            ap.add_argument("name", nargs="?")
    args = ap.parse_args(rest)
    config = locate(args.paths)
    cfg = load_config(config, args.base)
    if not index_file(cfg["l2"]).is_file():
        raise ValueError("未找到 L2 索引")
    flag = config.parent / ".local" / "pending"
    if op in ("session-end", "pending"):
        if op == "pending" and not args.clear:
            if args.hook:
                if flag.is_file():
                    print("Memory Expert: 上次会话结束后尚未复核。请先核对有无遗漏的可复用结论，未经授权不要写入。")
            else:
                print("待复核" if flag.is_file() else "无提醒")
            return 0
        if op == "session-end" and not args.apply:
            print("启用收尾提醒需 --apply")
            return 0
        authorize(cfg, args.actor)
        with locked(config.parent):
            flag = local_dir(config.parent) / "pending"
            if flag.is_symlink():
                raise ValueError("提醒文件路径异常")
            if op == "session-end":
                if not flag.exists():
                    atomic(flag, b"review\n", None)
            elif flag.exists():
                if flag.read_bytes() != b"review\n":
                    raise ValueError("非工具生成的提醒文件，保留原文件")
                flag.unlink()
        return 0
    if op == "detect":
        print(json.dumps(dict(paths=str(config), l2=cfg["l2"], name=cfg["name"],
                              version=VERSION, kit_version=cfg.get("version"), pending=flag.is_file(),
                              mode=cfg.get("mode", "single")), ensure_ascii=False))
        return 0
    if args.apply:
        authorize(cfg, args.actor)
        with locked(config.parent):
            return manage(op, args, config, cfg)
    return manage(op, args, config, cfg)


if __name__ == "__main__":
    sys.exit(cli(main))
