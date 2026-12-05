"""Read queries behind the comparison view and the dashboard."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Any

from unified_ai_search import Provider

from .runner import spent_this_month


class NotFound(Exception):
    pass


def get_run(conn: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    """One query with every provider's outcome and results, side by side."""
    run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise NotFound(run_id)
    calls = conn.execute(
        "SELECT * FROM calls WHERE run_id = ? ORDER BY id", (run_id,)
    ).fetchall()
    columns = []
    for call in calls:
        results = conn.execute(
            """SELECT rank, title, url, domain, snippet, published_date, score
               FROM results WHERE call_id = ? ORDER BY rank""",
            (call["id"],),
        ).fetchall()
        columns.append(
            {
                "provider": call["provider"],
                "status": call["status"],
                "result_count": call["result_count"],
                "latency_s": call["latency_s"],
                "cost_usd": call["cost_usd"],
                "cost_exact": None
                if call["cost_exact"] is None
                else bool(call["cost_exact"]),
                "request_id": call["request_id"],
                "error_class": call["error_class"],
                "error_message": call["error_message"],
                "http_status": call["http_status"],
                "results": [dict(r) for r in results],
            }
        )
    return {
        "id": run["id"],
        "query": run["query"],
        "category": run["category"],
        "source": run["source"],
        "created_at": run["created_at"],
        "columns": columns,
    }


def list_runs(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT r.id, r.query, r.category, r.created_at, r.source,
               (SELECT COALESCE(SUM(cost_usd), 0) FROM calls c
                WHERE c.run_id = r.id) AS cost_usd,
               (SELECT COUNT(*) FROM calls c WHERE c.run_id = r.id
                AND c.status = 'ok') AS ok,
               (SELECT COUNT(*) FROM calls c WHERE c.run_id = r.id
                AND c.status = 'error') AS failures,
               (SELECT MAX(latency_s) FROM calls c WHERE c.run_id = r.id
                AND c.status = 'ok') AS slowest_s
        FROM runs r ORDER BY r.created_at DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    pos = q * (len(ordered) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def _filters(category: str | None, source: str | None) -> tuple[str, list[Any]]:
    clauses, args = [], []
    if category:
        clauses.append("r.category = ?")
        args.append(category)
    if source:
        clauses.append("r.source = ?")
        args.append(source)
    return ("AND " + " AND ".join(clauses)) if clauses else "", args


def provider_stats(
    conn: sqlite3.Connection,
    category: str | None = None,
    source: str | None = None,
) -> list[dict[str, Any]]:
    """Per provider: reliability, speed, cost and result volume. Calls that were
    skipped by the budget guard or had no API key are counted separately and
    left out of the failure rate."""
    extra, args = _filters(category, source)
    calls = conn.execute(
        f"""SELECT c.id, c.provider, c.status, c.error_class, c.latency_s,
                   c.cost_usd, c.result_count,
                   (SELECT AVG(snippet_len) FROM results x
                    WHERE x.call_id = c.id) AS snippet_len,
                   (SELECT SUM(CASE WHEN published_date IS NOT NULL THEN 1 ELSE 0
                    END) FROM results x WHERE x.call_id = c.id) AS dated
            FROM calls c JOIN runs r ON r.id = c.run_id WHERE 1 = 1 {extra}""",
        args,
    ).fetchall()
    by: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for c in calls:
        by[c["provider"]].append(c)

    stats = []
    for provider in Provider:
        rows = by.get(provider.value, [])
        attempted = [r for r in rows if r["status"] in ("ok", "error")]
        ok = [r for r in attempted if r["status"] == "ok"]
        errors: dict[str, int] = defaultdict(int)
        for r in attempted:
            if r["status"] == "error":
                errors[r["error_class"] or "Unknown"] += 1
        latencies = [r["latency_s"] for r in ok if r["latency_s"] is not None]
        costs = [r["cost_usd"] for r in ok if r["cost_usd"] is not None]
        results = sum(r["result_count"] for r in ok)
        snippets = [r["snippet_len"] for r in ok if r["snippet_len"] is not None]
        stats.append(
            {
                "provider": provider.value,
                "calls": len(attempted),
                "ok": len(ok),
                "skipped": sum(1 for r in rows if r["status"] == "skipped"),
                "unavailable": sum(1 for r in rows if r["status"] == "unavailable"),
                "failure_rate": (len(attempted) - len(ok)) / len(attempted)
                if attempted
                else None,
                "errors": dict(errors),
                "latency_p50_s": _percentile(latencies, 0.5),
                "latency_p95_s": _percentile(latencies, 0.95),
                "latency_max_s": max(latencies) if latencies else None,
                "cost_per_query_usd": sum(costs) / len(costs) if costs else None,
                "cost_per_result_usd": sum(costs) / results
                if costs and results
                else None,
                "total_cost_usd": sum(costs),
                "mean_results": results / len(ok) if ok else None,
                "empty_rate": sum(1 for r in ok if r["result_count"] == 0) / len(ok)
                if ok
                else None,
                "mean_snippet_len": sum(snippets) / len(snippets) if snippets else None,
                "dated_share": sum(r["dated"] or 0 for r in ok) / results
                if results
                else None,
                "spent_this_month_usd": spent_this_month(conn, provider),
            }
        )
    return stats


def overlap(
    conn: sqlite3.Connection,
    category: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    """Mean Jaccard overlap of result URLs between each pair of providers, over
    runs where both answered, plus each provider's share of URLs that no other
    provider returned for the same query."""
    extra, args = _filters(category, source)
    urls: dict[str, dict[str, set[str]]] = defaultdict(dict)
    for row in conn.execute(
        f"""SELECT c.run_id, c.provider, x.url FROM calls c
            JOIN runs r ON r.id = c.run_id
            JOIN results x ON x.call_id = c.id
            WHERE c.status = 'ok' {extra}""",
        args,
    ):
        urls[row["run_id"]].setdefault(row["provider"], set()).add(
            row["url"].rstrip("/").lower()
        )
    names = [p.value for p in Provider]
    pairs: dict[tuple[str, str], list[float]] = defaultdict(list)
    unique: dict[str, list[float]] = defaultdict(list)
    for per_run in urls.values():
        for a in per_run:
            others: set[str] = set()
            for b in per_run:
                if b != a:
                    others |= per_run[b]
            if per_run[a] and len(per_run) > 1:
                unique[a].append(len(per_run[a] - others) / len(per_run[a]))
            for b in per_run:
                union = per_run[a] | per_run[b]
                if union:
                    pairs[(a, b)].append(len(per_run[a] & per_run[b]) / len(union))
    return {
        "providers": names,
        "jaccard": {
            a: {
                b: sum(pairs[(a, b)]) / len(pairs[(a, b)]) if pairs[(a, b)] else None
                for b in names
            }
            for a in names
        },
        "unique_share": {
            p: sum(unique[p]) / len(unique[p]) if unique[p] else None for p in names
        },
    }


def dashboard(
    conn: sqlite3.Connection,
    category: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    extra, args = _filters(category, source)
    runs = conn.execute(
        f"SELECT COUNT(*) FROM runs r WHERE 1 = 1 {extra}", args
    ).fetchone()[0]
    categories = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT category FROM runs WHERE category IS NOT NULL "
            "ORDER BY category"
        )
    ]
    return {
        "runs": runs,
        "category": category,
        "source": source,
        "categories": categories,
        "providers": provider_stats(conn, category, source),
        "overlap": overlap(conn, category, source),
    }
