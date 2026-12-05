# tests/live: opt-in calls to the real provider APIs

Run with `uv run pytest -m live -s`. Each provider's tests skip unless its key env var is set
(`TAVILY_API_KEY`, `EXA_API_KEY`, `PARALLEL_API_KEY`, `YDC_API_KEY`, `FIRECRAWL_API_KEY`).
Each test spends a few credits: one search with content, one extract of two URLs (one good, one
that should fail).

The tests assert only the normalized contract. They print the facts that `_shared/todo.md`
lists as open (raw body keys, captured headers, cost detail, per-URL failure shape) so a
person can settle them in the fact sheets. They never print or store key material.
