"""Reproducible synthetic retrieval smoke benchmark. No user files or network."""
import argparse
import datetime
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter

CLI = Path(__file__).resolve().parents[1] / "scripts" / "memory.py"
PAIRS = [
    ("库存预留", "存货锁定"), ("撤销订单", "取消交易"), ("快递跟踪", "物流查询"),
    ("批量上传", "批次导入"), ("优惠券", "代金券"), ("发票抬头", "开票名称"),
    ("rollback", "revert"), ("checkout", "结算页"), ("idempotency", "幂等性"),
    ("rateLimit", "限流"),
]


def benchmark(root, size):
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("MEMORY_BASE", None)

    def run(*args):
        result = subprocess.run([sys.executable, "-B", str(CLI), *args], cwd=root, env=env,
                                capture_output=True, encoding="utf-8")
        if result.returncode not in (0, 1) or (result.returncode and args[0] != "recall"):
            raise RuntimeError(result.stdout + result.stderr)
        return result.stdout

    run("init", "--l2", ".memory")
    folder = root / ".memory"
    config = folder / "memory-kit" / "memory_paths.json"
    today = datetime.date.today()
    for i in range(size):
        word = PAIRS[i][0] if i < len(PAIRS) else f"order-{i} 订单备注 交易明细 批次编号"
        text = (f"---\nscope: shop\ntype: fact\nstatus: active\nupdated: {today}\n"
                f"source: synthetic\ndescription: {word}\n---\n" + f"{word} 文档段落 {i}。\n" * 12)
        (folder / f"topic-{i}.md").write_text(text, encoding="utf-8")
    run("index", "--apply")
    queries = [(q, f"topic-{i}.md") for i, pair in enumerate(PAIRS) for q in pair]

    def search(q, cache=False):
        start = perf_counter()
        result = json.loads(run("recall", q, "--limit", "5", "--json", *(["--cache"] if cache else [])))
        return ((perf_counter() - start) * 1000, result["search"], [x["base"] for x in result["results"]])

    def profile(cache=False):
        samples = [search(q, cache) for q, _ in queries]
        hits = sum(target in row[2] for (_, target), row in zip(queries, samples))
        print(f"{samples[0][1]['engine']} Recall@5={hits}/{len(samples)} "
              f"median_ms={median(x[0] for x in samples):.1f} "
              f"median_files_ranked={median(x[1]['read'] for x in samples):.0f}")
        return [x[2] for x in samples]

    print(f"synthetic: {size} entries, {len(queries)} queries, CLI startup included")
    profile()
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg["synonyms"] = PAIRS
    config.write_text(json.dumps(cfg), encoding="utf-8")
    print("with synonym groups")
    expected = profile()
    cold, info, _ = search(queries[0][0], True)
    print(f"cold_ms={cold:.1f} {info}")
    actual = profile(True)
    if actual != expected or any(t not in row for (_, t), row in zip(queries, actual)):
        raise SystemExit("Ranking parity or synonym coverage failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=500)
    args = parser.parse_args()
    if args.size < len(PAIRS):
        parser.error("size must be at least 10")
    with tempfile.TemporaryDirectory() as d:
        benchmark(Path(d), args.size)
