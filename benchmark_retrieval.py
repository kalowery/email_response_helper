from __future__ import annotations

import argparse
import json
import random
import string
import sys
import tempfile
import time
from importlib import import_module
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
if str(PARENT) not in sys.path:
    sys.path.insert(0, str(PARENT))
PACKAGE_NAME = HERE.name
KnowledgeBase = import_module(f"{PACKAGE_NAME}.retrieval").KnowledgeBase


def _rand_words(n: int, rng: random.Random) -> str:
    words = []
    for _ in range(n):
        size = rng.randint(4, 11)
        words.append("".join(rng.choice(string.ascii_lowercase) for _ in range(size)))
    return " ".join(words)


def build_synthetic_corpus(root: Path, docs: int, urls: int, seed: int = 7) -> tuple[Path, Path]:
    rng = random.Random(seed)
    docs_dir = root / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    target_terms = [
        "api",
        "rate",
        "limits",
        "billing",
        "payment",
        "retry",
        "launch",
        "sender",
        "registration",
    ]

    for i in range(docs):
        lines = []
        lines.append(f"Synthetic document {i}")
        lines.append(_rand_words(120, rng))
        if i % 7 == 0:
            lines.append(" ".join(target_terms))
        if i % 11 == 0:
            lines.append("api rate limits payment retries")
        (docs_dir / f"doc_{i:05d}.md").write_text("\n".join(lines), encoding="utf-8")

    url_catalog = []
    for i in range(urls):
        content = _rand_words(80, rng)
        if i % 5 == 0:
            content += " api limits billing retry guidance"
        url_catalog.append(
            {
                "url": f"https://example.com/resource/{i}",
                "title": f"Resource {i}",
                "content": content,
            }
        )

    url_path = root / "urls.json"
    url_path.write_text(json.dumps(url_catalog), encoding="utf-8")
    return docs_dir, url_path


def run_benchmark(docs: int, urls: int, queries: int, top_k: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        docs_dir, url_path = build_synthetic_corpus(root, docs=docs, urls=urls)
        db_path = root / "bench.sqlite3"

        kb = KnowledgeBase(docs_root=docs_dir, url_catalog_path=url_path, sqlite_path=db_path)

        t0 = time.perf_counter()
        kb.refresh()
        refresh_s = time.perf_counter() - t0

        sample_queries = [
            "api rate limits payment retries",
            "sender registration launch checklist",
            "billing retry guidance",
            "contract sla support response windows",
        ]

        q_times = []
        for i in range(queries):
            q = sample_queries[i % len(sample_queries)]
            start = time.perf_counter()
            _ = kb.search(q, top_k=top_k)
            q_times.append(time.perf_counter() - start)

        q_times_sorted = sorted(q_times)
        mean_ms = (sum(q_times) / len(q_times)) * 1000.0
        p50_ms = q_times_sorted[len(q_times_sorted) // 2] * 1000.0
        p95_ms = q_times_sorted[int(len(q_times_sorted) * 0.95)] * 1000.0

        for i in range(min(10, docs)):
            p = docs_dir / f"doc_{i:05d}.md"
            p.write_text(p.read_text(encoding="utf-8") + "\napi billing retry", encoding="utf-8")

        t1 = time.perf_counter()
        kb.refresh()
        incr_refresh_s = time.perf_counter() - t1

        print("retrieval benchmark")
        print(f"sources={len(kb.sources)} docs={docs} urls={urls}")
        print(f"refresh_full_s={refresh_s:.4f}")
        print(f"refresh_incremental_s={incr_refresh_s:.4f}")
        print(f"search_mean_ms={mean_ms:.3f}")
        print(f"search_p50_ms={p50_ms:.3f}")
        print(f"search_p95_ms={p95_ms:.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--docs", type=int, default=2000)
    parser.add_argument("--urls", type=int, default=500)
    parser.add_argument("--queries", type=int, default=300)
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()

    run_benchmark(docs=args.docs, urls=args.urls, queries=args.queries, top_k=args.top_k)
