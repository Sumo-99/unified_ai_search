"""Fans one query out to every provider in parallel and records the outcome."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Protocol

import unified_ai_search
from unified_ai_search import (
    MissingAPIKeyError,
    PricingTable,
    Provider,
    SearchClient,
    SearchResponse,
)

from .config import Settings
from .db import transaction
from .recorder import CallOutcome, now_iso, record_call


class SearchClientLike(Protocol):
    def search(self, query: str, *, max_results: int = 10) -> SearchResponse: ...

    def close(self) -> None: ...


ClientFactory = Callable[[Provider, float], SearchClientLike]


def default_factory(provider: Provider, timeout: float) -> SearchClientLike:
    return SearchClient(provider, timeout=timeout)


def month_start(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()


def spent_this_month(conn: sqlite3.Connection, provider: Provider | None) -> float:
    sql = "SELECT COALESCE(SUM(cost_usd), 0) FROM calls WHERE created_at >= ?"
    args: list[Any] = [month_start()]
    if provider is not None:
        sql += " AND provider = ?"
        args.append(provider.value)
    return float(conn.execute(sql, args).fetchone()[0])


class Runner:
    """Holds one SDK client per provider and a concurrency limit per provider.

    Safe to share across threads: the API's worker threads all use one Runner,
    so Firecrawl's limit of 2 holds across simultaneous arena runs.
    """

    def __init__(
        self, settings: Settings, factory: ClientFactory = default_factory
    ) -> None:
        self.settings = settings
        self._factory = factory
        self._clients: dict[Provider, SearchClientLike] = {}
        self._missing: dict[Provider, str] = {}
        self._lock = threading.Lock()
        self._limits = {
            p: threading.BoundedSemaphore(settings.concurrency.get(p, 4))
            for p in Provider
        }

    def _client(self, provider: Provider) -> SearchClientLike | None:
        with self._lock:
            if provider in self._clients:
                return self._clients[provider]
            if provider in self._missing:
                return None
            try:
                client = self._factory(provider, self.settings.timeout_s)
            except MissingAPIKeyError as exc:
                self._missing[provider] = str(exc)
                return None
            self._clients[provider] = client
            return client

    def close(self) -> None:
        with self._lock:
            for client in self._clients.values():
                client.close()
            self._clients.clear()
            self._missing.clear()

    def availability(self) -> dict[str, str | None]:
        """Provider -> None when usable, else the reason it is not."""
        status: dict[str, str | None] = {}
        for provider in self.settings.providers:
            self._client(provider)
            status[provider.value] = self._missing.get(provider)
        return status

    def _over_budget(self, conn: sqlite3.Connection, provider: Provider) -> str | None:
        overall = self.settings.monthly_budget_usd
        if overall is not None and spent_this_month(conn, None) >= overall:
            return f"monthly arena budget of ${overall:.2f} reached"
        cap = self.settings.provider_budget_usd.get(provider)
        if cap is not None and spent_this_month(conn, provider) >= cap:
            return f"monthly {provider.value} budget of ${cap:.2f} reached"
        return None

    def _call(self, provider: Provider, query: str, max_results: int) -> CallOutcome:
        client = self._client(provider)
        if client is None:
            return CallOutcome(
                provider, "unavailable", note=self._missing.get(provider)
            )
        with self._limits[provider]:
            start = time.perf_counter()
            try:
                response = client.search(query, max_results=max_results)
            except Exception as exc:  # recorded, never raised to the caller
                return CallOutcome(
                    provider,
                    "error",
                    latency_s=time.perf_counter() - start,
                    error=exc,
                )
            return CallOutcome(
                provider,
                "ok",
                latency_s=time.perf_counter() - start,
                response=response,
            )

    def run_search(
        self,
        conn: sqlite3.Connection,
        query: str,
        *,
        category: str | None = None,
        source: str = "ui",
        max_results: int | None = None,
    ) -> str:
        query = query.strip()
        if not query:
            raise ValueError("query must not be empty")
        max_results = max_results or self.settings.max_results
        providers = list(self.settings.providers)

        skipped = {p: self._over_budget(conn, p) for p in providers}
        to_call = [p for p in providers if skipped[p] is None]

        outcomes: dict[Provider, CallOutcome] = {
            p: CallOutcome(p, "skipped", note=reason)
            for p, reason in skipped.items()
            if reason is not None
        }
        if to_call:
            with ThreadPoolExecutor(max_workers=len(to_call)) as pool:
                futures = {
                    p: pool.submit(self._call, p, query, max_results) for p in to_call
                }
                for p, future in futures.items():
                    outcomes[p] = future.result()

        run_id = uuid.uuid4().hex[:12]
        with transaction(conn):
            conn.execute(
                """
                INSERT INTO runs (
                    id, created_at, query, operation, params, category, source,
                    sdk_version, pricing_collected_on
                ) VALUES (?, ?, ?, 'search', ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    now_iso(),
                    query,
                    json.dumps({"max_results": max_results}),
                    category,
                    source,
                    unified_ai_search.__version__,
                    PricingTable().tavily_credit.collected_on.isoformat(),
                ),
            )
            for p in providers:
                record_call(conn, run_id, outcomes[p])
        return run_id
