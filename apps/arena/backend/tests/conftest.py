from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from unified_ai_search import (
    MissingAPIKeyError,
    Provider,
    RateLimitError,
    ReportedCost,
    SearchResponse,
    SearchResult,
    Usage,
)

from arena.api import create_app
from arena.config import Settings
from arena.db import connect
from arena.runner import Runner


class FakeClient:
    def __init__(self, provider: Provider, fail: bool = False) -> None:
        self.provider = provider
        self.fail = fail
        self.calls = 0

    def search(self, query: str, *, max_results: int = 10) -> SearchResponse:
        self.calls += 1
        if self.fail:
            raise RateLimitError("slow down", retry_after=2.0)
        n = 3
        results = [
            SearchResult(
                title=f"{self.provider.value} {i}",
                url=f"https://www.example.com/{self._path(i)}/{i}",
                snippet="x" * (10 * (i + 1)),
            )
            for i in range(n)
        ]
        return SearchResponse(
            provider=self.provider,
            query=query,
            results=results,
            usage=Usage(
                latency_s=0.1,
                result_count=n,
                reported=ReportedCost(amount=0.01, exact=False, detail={"credits": 1}),
            ),
            raw={"ok": True},
        )

    def _path(self, i: int) -> str:
        return "shared" if i == 0 else self.provider.value

    def close(self) -> None:
        pass


def make_factory(failing: set[Provider], missing: set[Provider]):  # type: ignore[no-untyped-def]
    def factory(provider: Provider, timeout: float) -> FakeClient:
        if provider in missing:
            raise MissingAPIKeyError(f"{provider.value}: set its API key")
        return FakeClient(provider, fail=provider in failing)

    return factory


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(db_path=str(tmp_path / "arena.db"))


@pytest.fixture
def runner(settings: Settings) -> Iterator[Runner]:
    r = Runner(settings, make_factory({Provider.EXA}, {Provider.YOU}))
    yield r
    r.close()


@pytest.fixture
def conn(settings: Settings):  # type: ignore[no-untyped-def]
    c = connect(settings.db_path)
    yield c
    c.close()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings, make_factory({Provider.EXA}, {Provider.YOU}))
    with TestClient(app) as tc:
        yield tc
