import json
import os
from typing import Any

import pytest

from unified_ai_search import ExtractResponse, Provider, SearchClient, SearchResponse

GOOD_URL = "https://en.wikipedia.org/wiki/Web_search_engine"
# Resolves, but the path should 404: shows each provider's failed-extract shape.
BAD_URL = "https://example.com/unified-ai-search-live-test-missing-page"
QUERY = "what is a web search engine"


def client_for(provider: Provider, env_var: str) -> SearchClient:
    if not os.getenv(env_var):
        pytest.skip(f"{env_var} not set")
    return SearchClient(provider, timeout=90)


def _shape(value: Any, depth: int = 0) -> Any:
    """Keys and types only, so printed output never carries page text or secrets."""
    if depth > 2:
        return type(value).__name__
    if isinstance(value, dict):
        return {k: _shape(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(value[0], depth + 1)] if value else []
    return type(value).__name__


def report(label: str, response: SearchResponse | ExtractResponse) -> None:
    usage = response.usage
    cost = usage.reported
    print(f"\n=== {label} ===")
    print("request_id:", usage.request_id)
    print("latency_s:", round(usage.latency_s, 3), "result_count:", usage.result_count)
    if cost is not None:
        print("cost:", cost.amount, "exact:", cost.exact)
        print("cost detail:", json.dumps(cost.detail, default=str))
    print("extras keys:", sorted(response.extras))
    print("raw shape:", json.dumps(_shape(response.raw), default=str))
    if isinstance(response, ExtractResponse):
        for failure in response.failed:
            print("failed:", failure.url, "->", failure.error)


def check_search(client: SearchClient, label: str) -> SearchResponse:
    response = client.search(QUERY, max_results=3, include_content=True)
    report(f"{label} search", response)
    assert response.results, "expected at least one result"
    assert all(r.url for r in response.results)
    assert response.usage.reported is not None
    return response


def check_extract(client: SearchClient, label: str) -> ExtractResponse:
    response = client.extract([GOOD_URL, BAD_URL])
    report(f"{label} extract", response)
    returned = {r.url for r in response.results} | {f.url for f in response.failed}
    assert GOOD_URL in returned or any(GOOD_URL.rstrip("/") in u for u in returned), (
        "the good URL should come back as a result or a failure"
    )
    assert any(r.content for r in response.results), "expected content for one URL"
    return response
