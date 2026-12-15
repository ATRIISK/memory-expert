"""Create, save, recall and verify a disposable project without network access."""
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CLI = Path(__file__).resolve().parents[1] / "scripts" / "memory.py"


def demo(root):
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("MEMORY_BASE", None)

    def run(*args):
        return subprocess.check_output([sys.executable, "-B", str(CLI), *args], cwd=root,
                                       env=env, encoding="utf-8")

    run("init", "--l2", ".memory", "--name", "Shipping")
    draft = root / "draft.md"
    draft.write_text(f"""---
scope: project
type: decision
status: active
updated: {datetime.date.today()}
source: design/units.md
description: Weight units
---
Store parcel weights in grams.
""", encoding="utf-8")
    run("save", "units.md", "--input", draft, "--apply")
    cfg = root / ".memory/memory-kit/memory_paths.json"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    data["synonyms"] = [["package", "parcel", "包裹"]]
    cfg.write_text(json.dumps(data), encoding="utf-8")
    row = json.loads(run("recall", "package", "--cache", "--json"))["results"][0]
    if row["base"] != "units.md":
        raise RuntimeError("unexpected match")
    print(row["snippet"])
    print(run("check", "--strict", "--quiet").strip())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        demo(Path(folder))
