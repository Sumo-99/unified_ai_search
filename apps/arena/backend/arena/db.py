"""SQLite storage: one file, three tables (runs, calls, results)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    query TEXT NOT NULL,
    operation TEXT NOT NULL DEFAULT 'search',
    params TEXT NOT NULL,
    category TEXT,
    source TEXT NOT NULL,
    sdk_version TEXT NOT NULL,
    pricing_collected_on TEXT
);

CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(id),
    provider TEXT NOT NULL,
    status TEXT NOT NULL,
    error_class TEXT,
    error_message TEXT,
    http_status INTEGER,
    retry_after REAL,
    latency_s REAL,
    request_id TEXT,
    result_count INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL,
    cost_exact INTEGER,
    cost_detail TEXT,
    extras TEXT,
    raw BLOB,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS calls_run ON calls(run_id);
CREATE INDEX IF NOT EXISTS calls_provider_time ON calls(provider, created_at);

CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id INTEGER NOT NULL REFERENCES calls(id),
    rank INTEGER NOT NULL,
    url TEXT NOT NULL,
    domain TEXT,
    title TEXT,
    snippet TEXT,
    snippet_len INTEGER NOT NULL DEFAULT 0,
    content_len INTEGER NOT NULL DEFAULT 0,
    published_date TEXT,
    score REAL
);
CREATE INDEX IF NOT EXISTS results_call ON results(call_id);

"""


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
