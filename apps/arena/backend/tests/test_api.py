def test_run_shows_all_providers_side_by_side(client):
    run = client.post("/api/runs", json={"query": "ramen", "category": "local"}).json()
    by = {c["provider"]: c for c in run["columns"]}
    assert list(by) == ["you", "exa", "parallel", "tavily", "firecrawl"]
    assert by["tavily"]["status"] == "ok"
    assert len(by["tavily"]["results"]) == 3
    assert by["tavily"]["cost_usd"] == 0.01
    assert by["exa"]["error_class"] == "RateLimitError"
    assert by["you"]["status"] == "unavailable"
    again = client.get(f"/api/runs/{run['id']}").json()
    assert again == run


def test_errors(client):
    assert client.post("/api/runs", json={"query": ""}).status_code == 422
    assert client.post("/api/runs", json={"query": "   "}).status_code == 422
    assert client.get("/api/runs/nope").status_code == 404


def test_dashboard_and_history(client):
    for q in ["a", "b", "c"]:
        client.post("/api/runs", json={"query": q, "category": "news"})
    client.post("/api/runs", json={"query": "d", "category": "local"})
    board = client.get("/api/dashboard").json()
    assert board["runs"] == 4
    assert board["categories"] == ["local", "news"]
    stats = {s["provider"]: s for s in board["providers"]}
    assert stats["exa"]["failure_rate"] == 1.0
    assert stats["exa"]["errors"] == {"RateLimitError": 4}
    assert stats["you"]["calls"] == 0 and stats["you"]["unavailable"] == 4
    assert stats["tavily"]["cost_per_query_usd"] == 0.01
    assert abs(stats["tavily"]["cost_per_result_usd"] - 0.01 / 3) < 1e-9
    assert stats["tavily"]["latency_p50_s"] == 0.1
    jac = board["overlap"]["jaccard"]
    # Each provider returns 1 shared URL and 2 of its own: 1 / 5 overlap.
    assert abs(jac["tavily"]["parallel"] - 0.2) < 1e-9
    assert jac["tavily"]["tavily"] == 1.0
    assert abs(board["overlap"]["unique_share"]["tavily"] - 2 / 3) < 1e-9

    news = client.get("/api/dashboard?category=news").json()
    assert news["runs"] == 3

    history = client.get("/api/runs").json()
    assert len(history) == 4
    assert history[0]["query"] == "d"
    assert history[0]["ok"] == 3 and history[0]["failures"] == 1

    health = client.get("/api/health").json()
    assert health["providers"]["you"] is not None
    assert health["providers"]["tavily"] is None
