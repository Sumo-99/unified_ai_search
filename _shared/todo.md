# Recorded TODOs

## Before publishing to PyPI
- **Clean up the ICM build structure.** Delete `stages/`, `_templates/`, and per-run `output/` reports. The codebase at publish time should look like a normal Python package.
- **Fold `_shared/providers/*.md` into `docs/providers/`** — these are living reference docs useful for maintaining the SDK when APIs change. Keep them in the repo, just organized as docs, not as ICM factory files.
- Update `_shared/agent-tools.md` reference in CLAUDE.md if CLAUDE.md is kept as project docs (otherwise delete it too).

## Next after v1
- **Automate refresh of the provider option models and the pricing table from provider docs via the Context7 MCP.** v1 keeps both manual and configurable.
- Async siblings (`AsyncSearcher`, `AsyncExtractor`) beside the sync ABCs.
- Optional shared connection pool through the `HttpSearchProvider._build_http_client` seam.
- Optional `sources` parameter to promote news and images into normalized results.
- You.com account-balance reconciliation (`GET https://api.you.com/v1/billing/account_balance`) as an audit feature, not per-call.
- Dynamic provider switching by parameter.
- Decide whether the client's default HTTP timeout (30 s) should rise for Firecrawl, whose scrape default is 60 s. The README tells callers to pass `timeout=90` for now.
- The README restates the per-provider caveats and error table for public readers. When an adapter's behavior changes, update its fact sheet first, then the README row.

## Open facts to settle with `live` tests
Run `uv run pytest -m live -s` with keys set (see `tests/live/CONTEXT.md`). First run 2026-12-05: all 10 passed; results are recorded in each fact sheet.
- Settled: real payload shapes for all five; per-URL failure shapes for all five; Firecrawl search returns `creditsUsed`, scrape returns no ID; `TAVILY_API_KEY` works.
- You.com: a 404 page comes back as normal content with no status, so it counts as a result, not a failure. Decide whether to detect error pages (for example by title) or document it. Whether such pages are billed is still open (needs an `account_balance` diff).
- Firecrawl: dollars per credit depends on the plan; the table keeps the Hobby pay-as-you-go rate.
- Retry-After behavior on 429 for every provider except Tavily (documented header).
