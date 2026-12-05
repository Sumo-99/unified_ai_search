"""Turns SDK responses and exceptions into rows. Lives in the app so the SDK
stays untouched."""

from __future__ import annotations

import json
import sqlite3
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from unified_ai_search import (
    Provider,
    ProviderAPIError,
    RateLimitError,
    SearchResponse,
)

MAX_ERROR_CHARS = 500


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class CallOutcome:
    """What happened when one provider handled one query."""

    provider: Provider
    status: str  # ok | error | skipped | unavailable
    latency_s: float | None = None
    response: SearchResponse | None = None
    error: BaseException | None = None
    note: str | None = None  # reason for skipped / unavailable


def _error_fields(error: BaseException | None) -> dict[str, Any]:
    if error is None:
        return {
            "error_class": None,
            "error_message": None,
            "http_status": None,
            "retry_after": None,
        }
    return {
        "error_class": type(error).__name__,
        "error_message": str(error)[:MAX_ERROR_CHARS],
        "http_status": getattr(error, "status_code", None)
        if isinstance(error, ProviderAPIError)
        else None,
        "retry_after": error.retry_after if isinstance(error, RateLimitError) else None,
    }


def _domain(url: str) -> str | None:
    host = urlparse(url).hostname
    if host is None:
        return None
    return host[4:] if host.startswith("www.") else host


def record_call(conn: sqlite3.Connection, run_id: str, outcome: CallOutcome) -> int:
    response = outcome.response
    usage = response.usage if response else None
    reported = usage.reported if usage else None
    errors = _error_fields(outcome.error)
    if outcome.note and errors["error_message"] is None:
        errors["error_message"] = outcome.note
    cur = conn.execute(
        """
        INSERT INTO calls (
            run_id, provider, status, error_class, error_message,
            http_status, retry_after, latency_s, request_id, result_count,
            cost_usd, cost_exact, cost_detail, extras, raw, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            outcome.provider.value,
            outcome.status,
            errors["error_class"],
            errors["error_message"],
            errors["http_status"],
            errors["retry_after"],
            # The SDK times the HTTP call itself; fall back to our wall clock.
            usage.latency_s if usage else outcome.latency_s,
            usage.request_id if usage else None,
            usage.result_count if usage else 0,
            reported.amount if reported else None,
            int(reported.exact) if reported else None,
            json.dumps(reported.detail, default=str) if reported else None,
            json.dumps(response.extras, default=str) if response else None,
            zlib.compress(json.dumps(response.raw, default=str).encode())
            if response
            else None,
            now_iso(),
        ),
    )
    call_id = cur.lastrowid
    assert call_id is not None
    if response is not None:
        conn.executemany(
            """
            INSERT INTO results (
                call_id, rank, url, domain, title, snippet, snippet_len,
                content_len, published_date, score
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    call_id,
                    rank,
                    r.url,
                    _domain(r.url),
                    r.title,
                    r.snippet,
                    len(r.snippet or ""),
                    len(r.content or ""),
                    r.published_date.isoformat() if r.published_date else None,
                    r.score,
                )
                for rank, r in enumerate(response.results, start=1)
            ],
        )
    return call_id


def load_raw(blob: bytes | None) -> Any:
    return None if blob is None else json.loads(zlib.decompress(blob))
