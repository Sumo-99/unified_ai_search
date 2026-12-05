"""HTTP API for the comparison UI and dashboard.

Run with: uv run uvicorn arena.api:app --reload
"""

# No `from __future__ import annotations` here: FastAPI resolves the `Conn`
# dependency alias at runtime, and it is local to create_app.

import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import store
from .config import Settings
from .db import connect
from .runner import ClientFactory, Runner, default_factory, spent_this_month

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class RunIn(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    category: str | None = Field(default=None, max_length=64)


def create_app(
    settings: Settings | None = None, factory: ClientFactory = default_factory
) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        connect(settings.db_path).close()  # create the schema up front
        app.state.runner = Runner(settings, factory)
        yield
        app.state.runner.close()

    app = FastAPI(title="Search Arena", lifespan=lifespan)

    def get_conn() -> Iterator[sqlite3.Connection]:
        conn = connect(settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    Conn = Annotated[sqlite3.Connection, Depends(get_conn)]

    def runner(request: Request) -> Runner:
        r: Runner = request.app.state.runner
        return r

    @app.get("/api/health")
    def health(conn: Conn, request: Request) -> dict[str, Any]:
        return {
            "providers": runner(request).availability(),
            "budget": {
                "monthly_usd": settings.monthly_budget_usd,
                "spent_usd": spent_this_month(conn, None),
                "per_provider_usd": {
                    p.value: cap for p, cap in settings.provider_budget_usd.items()
                },
            },
        }

    # Plain `def` endpoints run in FastAPI's thread pool, which suits the
    # synchronous SDK.
    @app.post("/api/runs")
    def create_run(body: RunIn, conn: Conn, request: Request) -> dict[str, Any]:
        try:
            run_id = runner(request).run_search(
                conn, body.query, category=body.category or None
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return store.get_run(conn, run_id)

    @app.get("/api/runs")
    def runs(conn: Conn, limit: int = 50) -> list[dict[str, Any]]:
        return store.list_runs(conn, min(max(limit, 1), 500))

    @app.get("/api/runs/{run_id}")
    def run(run_id: str, conn: Conn) -> dict[str, Any]:
        try:
            return store.get_run(conn, run_id)
        except store.NotFound:
            raise HTTPException(404, "run not found") from None

    @app.get("/api/dashboard")
    def board(
        conn: Conn, category: str | None = None, source: str | None = None
    ) -> dict[str, Any]:
        return store.dashboard(conn, category or None, source or None)

    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="ui")

    return app


def __getattr__(name: str) -> Any:
    # `uvicorn arena.api:app` builds the app lazily so importing this module in
    # tests does not read the environment or touch a database.
    if name == "app":
        return create_app()
    raise AttributeError(name)
