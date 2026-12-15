"""Shared file format, project boundaries and guarded writes. Stdlib only."""
import contextlib
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

VERSION = "0.1.0"
REQUIRED = ("scope", "type", "status", "source", "updated")
LABELS = dict(active="有效", candidate="候选", historical="历史", revoked="已撤销")
START, END = ("<!-- MEMORY-AUTO:" + s + " -->" for s in ("START", "END"))
HERE = Path(__file__).resolve().parent
CONFIG = "memory_paths.json"
MODES = ("single", "primary-writer", "shared-writer")


def resolve_path(value, base):
    return os.path.abspath(os.path.join(base, os.path.expandvars(os.path.expanduser(str(value)))))


def locate(explicit=None):
    if explicit:
        return Path(explicit).expanduser().resolve()
    if HERE.name == "memory-kit":
        if not (HERE / CONFIG).is_file():
            raise ValueError("本项目 memory-kit 缺少配置，拒绝读取其他项目")
        return HERE / CONFIG
    for root in (Path.cwd(), *Path.cwd().parents):
        candidates = [root / folder / CONFIG for folder in
                      ('.memory/memory-kit', 'memory-kit', '.claude/memory-kit')]
        found = [p for p in candidates if p.is_file()]
        if len(found) > 1:
            raise ValueError("多个项目配置，请指定 --paths")
        if found:
            return found[0]
        if (root / '.git').exists() or (root / '.memory').exists():
            break
    raise ValueError("未定位当前项目，请指定 --paths 或先初始化")


def load_config(path, base=None):
    cfg = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(cfg, dict) or not isinstance(cfg.get("l2"), str) or not cfg["l2"]:
        raise ValueError("配置缺少 l2")
    override = base or os.getenv("MEMORY_BASE")
    anchor = resolve_path(override, os.getcwd()) if override else resolve_path(cfg.get("base", "."), path.parent)
    cfg["base"] = anchor
    cfg["l2"] = resolve_path(cfg["l2"], anchor)
    cfg.setdefault("name", "项目")
    for key in ("l1", "l3"):
        items = cfg.get(key) or []
        if isinstance(items, str):
            items = [items]
        if not isinstance(items, list) or not all(isinstance(x, str) and x for x in items):
            raise ValueError("无效路径 " + key)
        cfg[key] = [resolve_path(x, anchor) for x in items]
    roots = [cfg["l2"], *cfg["l3"], *cfg["l1"]]
    if len(set(Path(x).resolve() for x in roots)) != len(roots):
        raise ValueError("各层目录不可重复")
    if not isinstance(cfg.get("l1_lag_days", 3), int):
        raise ValueError("l1_lag_days 需为整数")
    if not isinstance(cfg.get("num_patterns", []), list):
        raise ValueError("num_patterns 需为列表")
    groups = cfg.get("synonyms", [])
    if not isinstance(groups, list) or any(
            not isinstance(g, list) or len(g) < 2 or
            not all(isinstance(x, str) and x.strip() for x in g) for g in groups):
        raise ValueError("synonyms 需为同义词分组列表，每组至少两个非空字符串")
    return cfg


def local_dir(kit):
    folder = kit / ".local"
    if folder.is_symlink() or folder.resolve().parent != kit.resolve():
        raise ValueError("本地状态目录越界")
    folder.mkdir(exist_ok=True, mode=0o700)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        try:
            with ignore.open("x", encoding="ascii") as f:
                f.write("*\n")
        except FileExistsError:
            pass  # another local client initialized this directory
    return folder


def index_file(root):
    path = Path(root) / "MEMORY.md"
    if path.is_symlink() or path.resolve().parent != Path(root).resolve():
        raise ValueError("索引越界")
    return path


def parse_fm(text):
    """Only top-level scalars and indented scalar lists, never execute YAML."""
    text = text.lstrip("\ufeff")
    match = re.match(r"---[ \t]*\r?\n(.*?)^---[ \t]*\r?(?:\n|$)", text, re.M | re.S)
    if not match:
        return {}, text
    fm = {}
    key = None
    for line in match[1].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0].isspace():
            if key and line.strip().startswith("- "):
                item = line.strip()[2:].strip().strip("'\"")
                fm[key] = (fm[key] + "," + item).strip(",")
            continue
        key, sep, value = line.partition(":")
        key = key.strip() if sep else None
        if key:
            if key in fm:
                raise ValueError("重复字段 " + key)
            fm[key] = value.strip().strip("'\"")
    return fm, text[match.end():]


def values(fm, key):
    return [s.strip(" '\"") for s in fm.get(key, "").strip("[]").split(",") if s.strip()]


def is_daily_log(name):
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", name))


def entries(folder):
    # Only direct regular children. DirEntry avoids resolving the whole
    # ancestor chain once per document on Windows.
    if not Path(folder).is_dir():
        return
    with os.scandir(folder) as directory:
        for item in sorted(directory, key=lambda f: f.name):
            if not item.name.endswith(".md") or item.name in ("MEMORY.md", "SCHEMA.md") or is_daily_log(item.name):
                continue
            if item.is_symlink():
                raise ValueError("条目越界 " + item.name)
            if item.is_file(follow_symlinks=False):
                yield Path(item.path)


def parse_index_lines(text):
    return re.findall(r"^- \[(.+?)\]\((.+?\.md)\)(.*)$", text, re.M)


def marker(tail):
    m = re.search(r"[｜|]\s*(候选|有效|历史|已撤销)\s*·\s*((?:\d{4}-)?\d{1,2}-\d{1,2})\s*$", tail)
    return m.groups() if m else ("", "")


def aligned(fm, tail):
    label, date = marker(tail)
    updated = fm.get("updated", "")
    return bool(label and LABELS.get(fm.get("status")) == label and
                date in (updated, updated[5:]) and valid_date(updated))


# Detection and output masking use the same patterns. Never print matched values.
SECRET_RULES = (
    ("私钥块", r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----[\s\S]*?(?:-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|\Z)"),
    ("连接串", r"\b[a-z][a-z0-9+.-]*://[^\s/@:]*:[^\s/]+@[^\s/]+"),
    ("访问密钥", r"(?<![a-z0-9])(?:sk-[a-z0-9_-]{16,}|(?:AKIA|ASIA)[A-Z0-9]{16}|gh[pousr]_[a-z0-9]{24,}|github_pat_[a-z0-9_]{20,})"),
    ("凭据", r"""(?:\b(?:password|passwd|(?:access[_-]?)?token|api[_-]?key|authorization)["']?[ \t]*[:=]|(?:密码|口令)[ \t]*(?:是|为|[:：=])|\bBearer[ \t]+)[ \t]*(?:(?:Basic|Bearer)[ \t]+)?(?!["']?(?:[<$*{]|…))(?:"[^"\r\n]+"|'[^'\r\n]+'|[^\s"'<>，。;`]+)"""),
)
SECRET_RE = re.compile("|".join(f"({pattern})" for _, pattern in SECRET_RULES), re.I)


def redact(text):
    return SECRET_RE.sub("***", text)


def valid_date(s):
    try:
        return datetime.date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def render(root, original, parsed=None):
    if original.count(START) != 1 or original.count(END) != 1 or original.index(START) > original.index(END):
        raise ValueError("需要唯一、有序的自动区标记，手工索引保持原样")
    before, rest = original.split(START)
    _, after = rest.split(END)
    rows = []
    if parsed is None:
        parsed = {p.name: parse_fm(p.read_text(encoding="utf-8-sig"))[0] for p in entries(root)}
    for name, fm in sorted(parsed.items()):
        path = Path(name)
        label = LABELS.get(fm.get("status"))
        if START in str(fm) or END in str(fm):
            raise ValueError("条目不可包含索引控制标记")
        if not label or not valid_date(fm.get("updated", "")) or re.search(r"[\[\]()\\]", path.name):
            raise ValueError(f"{path.name} 状态、日期或文件名无效")
        title = fm.get("name") or path.stem
        if re.search(r"[\[\]]", title):
            raise ValueError("name 不应含方括号")
        if SECRET_RE.search(title + " " + fm.get("description", "")):
            raise ValueError("索引字段含疑似敏感值，请先清理")
        rows.append(f"- [{title}]({path.name}) — {fm.get('description', '')} ｜ {label} · {fm['updated']}")
    nl = "\r\n" if "\r\n" in original else "\n"
    return before + nl.join([START, *rows, END]) + after


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data, expected):
    """Compare against bytes seen by caller immediately before replacement."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError("拒绝替换链接 " + str(path))
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            temp.unlink()
            raise
    try:
        if (path.read_bytes() if path.exists() else None) != expected:
            raise ValueError("文件已发生变化，请重新读取 " + str(path))
        if expected is not None:
            temp.chmod(path.stat().st_mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def authorize(cfg, actor):
    mode = cfg.get("mode", "single")
    if mode not in MODES:
        raise ValueError("未知协作模式")
    if mode == "primary-writer" and (not actor or actor != cfg.get("primary")):
        raise ValueError("仅登记的主写入者可写，请核对 --actor")


@contextlib.contextmanager
def locked(kit):
    lock = Path(kit) / ".memory.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise ValueError("项目写入锁已占用，确认无写入进程后再处理残留锁")
    try:
        yield
    finally:
        lock.rmdir()


def cli(main):
    try:
        return main()
    except (ValueError, OSError) as exc:
        print("错误：", redact(str(exc)), file=sys.stderr)
        return 2
