"""Batch runner: send a query set through every provider and print a summary.

    uv run arena-batch queries/sample.csv
    uv run arena-batch queries/sample.csv --limit 5 --category news

The CSV has columns `query` and optional `category`. A plain text file with one
query per line also works.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

from .config import Settings
from .db import connect
from .runner import Runner
from .store import provider_stats


def read_queries(path: Path) -> list[tuple[str, str | None]]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".csv":
        rows = csv.DictReader(text.splitlines())
        return [
            (r["query"].strip(), (r.get("category") or "").strip() or None)
            for r in rows
            if r.get("query", "").strip()
        ]
    return [(line.strip(), None) for line in text.splitlines() if line.strip()]


def _fmt(value: float | None, pattern: str) -> str:
    return "-" if value is None else pattern.format(value)


def print_summary(stats: list[dict[str, Any]]) -> None:
    header = (
        f"{'provider':<10} {'calls':>5} {'fail%':>6} {'p50 s':>6} "
        f"{'p95 s':>6} {'$/query':>8} {'results':>7}"
    )
    print(header)
    print("-" * len(header))
    for s in stats:
        rate = s["failure_rate"]
        print(
            f"{s['provider']:<10} {s['calls']:>5} "
            f"{_fmt(None if rate is None else 100 * rate, '{:.0f}'):>6} "
            f"{_fmt(s['latency_p50_s'], '{:.2f}'):>6} "
            f"{_fmt(s['latency_p95_s'], '{:.2f}'):>6} "
            f"{_fmt(s['cost_per_query_usd'], '{:.4f}'):>8} "
            f"{_fmt(s['mean_results'], '{:.1f}'):>7}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("queries", type=Path)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--category", default=None, help="only this category")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    queries = read_queries(args.queries)
    if args.category:
        queries = [q for q in queries if q[1] == args.category]
    if args.limit:
        queries = queries[: args.limit]
    if not queries:
        print("no queries to run", file=sys.stderr)
        return 1

    conn = connect(settings.db_path)
    runner = Runner(settings)
    missing = {p: why for p, why in runner.availability().items() if why}
    for provider, why in missing.items():
        print(f"skipping {provider}: {why}", file=sys.stderr)
    try:
        for i, (query, category) in enumerate(queries, start=1):
            run_id = runner.run_search(conn, query, category=category, source="batch")
            statuses = conn.execute(
                "SELECT provider, status FROM calls WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
            summary = " ".join(f"{r['provider']}={r['status']}" for r in statuses)
            print(f"[{i}/{len(queries)}] {query[:60]!r} {summary}")
    finally:
        runner.close()
    print()
    print_summary(provider_stats(conn))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
