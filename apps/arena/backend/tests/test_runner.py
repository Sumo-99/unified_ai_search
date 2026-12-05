from dataclasses import replace

import pytest
from unified_ai_search import Provider

from arena.recorder import load_raw
from arena.runner import Runner
from tests.conftest import make_factory


def test_run_records_every_provider_with_its_outcome(runner, conn):
    run_id = runner.run_search(conn, "ramen", category="local")
    calls = {
        r["provider"]: r
        for r in conn.execute("SELECT * FROM calls WHERE run_id = ?", (run_id,))
    }
    assert set(calls) == {p.value for p in Provider}
    assert calls["tavily"]["status"] == "ok"
    assert calls["tavily"]["cost_usd"] == 0.01
    assert load_raw(calls["tavily"]["raw"]) == {"ok": True}
    assert calls["exa"]["status"] == "error"
    assert calls["exa"]["error_class"] == "RateLimitError"
    assert calls["exa"]["retry_after"] == 2.0
    assert calls["exa"]["latency_s"] is not None
    assert calls["you"]["status"] == "unavailable"
    n = conn.execute(
        "SELECT COUNT(*) FROM results x JOIN calls c ON c.id = x.call_id "
        "WHERE c.run_id = ?",
        (run_id,),
    ).fetchone()[0]
    assert n == 9  # three providers answered with 3 results each
    domain = conn.execute("SELECT domain FROM results LIMIT 1").fetchone()[0]
    assert domain == "example.com"


def test_budget_guard_skips_provider_over_its_cap(settings, conn):
    settings = replace(settings, provider_budget_usd={Provider.TAVILY: 0.015})
    runner = Runner(settings, make_factory(set(), set()))
    runner.run_search(conn, "one")
    runner.run_search(conn, "two")
    run3 = runner.run_search(conn, "three")
    row = conn.execute(
        "SELECT status, error_message FROM calls WHERE run_id = ? AND provider = ?",
        (run3, "tavily"),
    ).fetchone()
    assert row["status"] == "skipped"
    assert "budget" in row["error_message"]


def test_overall_budget_skips_everything(settings, conn):
    settings = replace(settings, monthly_budget_usd=0.0)
    runner = Runner(settings, make_factory(set(), set()))
    run_id = runner.run_search(conn, "q")
    statuses = {
        r[0] for r in conn.execute("SELECT status FROM calls WHERE run_id=?", (run_id,))
    }
    assert statuses == {"skipped"}


def test_empty_query_rejected(runner, conn):
    with pytest.raises(ValueError):
        runner.run_search(conn, "   ")


def test_provider_concurrency_limit_holds(settings, conn):
    import threading
    import time

    from tests.conftest import FakeClient

    active = {"now": 0, "peak": 0}
    lock = threading.Lock()

    class Slow(FakeClient):
        def search(self, query, *, max_results=10):
            with lock:
                active["now"] += 1
                active["peak"] = max(active["peak"], active["now"])
            time.sleep(0.05)
            with lock:
                active["now"] -= 1
            return super().search(query, max_results=max_results)

    settings = replace(settings, providers=(Provider.FIRECRAWL,))
    runner = Runner(settings, lambda p, t: Slow(p))
    # Each thread needs its own connection for writes.
    from arena.db import connect

    threads = [
        threading.Thread(
            target=lambda i=i: runner.run_search(connect(settings.db_path), f"q{i}")
        )
        for i in range(5)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert active["peak"] <= 2
