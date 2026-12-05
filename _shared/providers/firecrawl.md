# Firecrawl: API facts

- Enum: `firecrawl` | Env var: `FIRECRAWL_API_KEY` (env var name from SDK docs, unconfirmed on the API pages) | Auth: `Authorization: Bearer fc-...` (the only documented scheme)
- Base URL: `https://api.firecrawl.dev` (OpenAPI server `.../v2`) | Search: `POST /v2/search` | Extract: **no multi-URL sync endpoint**. `POST /v2/scrape` takes one URL; `/v2/batch/scrape` is async with polling.

## Search: normalized to native
| Normalized | Native | Notes |
|---|---|---|
| `query` | `query` | max 500 characters |
| `max_results` | `limit` | default 10, 1-100, `MAX_RESULTS_CAP = 100`, per source type |
| `include_domains` / `exclude_domains` | `includeDomains` / `excludeDomains` | mutually exclusive: with both, the SDK sends includes only (WARNING); bare hostnames |
| `include_content` | `scrapeOptions: {formats: ["markdown"]}` | plain string formats are documented |

Curated kwargs: `sources` (`web`/`news`/`images` as plain strings; `alexandria` excluded), `categories` (`developer`/`research`/`pdf`; sent as `[{type}]` objects), `tbs`, `location`, `country` (default `US`), `timeout` (ms, default 60000), `safe`, `highlights` (default **true** on the API; false returns provider descriptions), `ignoreInvalidURLs`. `enterprise` (ZDR search, 10 credits per 10 results) is not curated. The `research` category behavior changes on 2026-11-16.

## Search response
`{success, data:{web[], news[], images[]}, warning, id, creditsUsed}`. Flatten `web` only; `news` and `images` go to response extras; `warning` -> extras.
Per web result: `title`, `url`, `description` -> `snippet`, `markdown` -> `content` (only when content is requested), `position`, `metadata{...}` and `links` -> extras. No score, no published date (`published_date = None`; news items carry a free-form `date` such as "3 months ago"). `id` -> `usage.request_id`. No latency.
The feature guide's "Response with Scraped Content" example still shows the v1 shape (`data` as a flat list); the SDK accepts it as `web`.

## Extract (v1 approach)
Concurrent single-URL `POST /v2/scrape` calls through a bounded pool (`EXTRACT_WORKERS = 2`, the Free plan's concurrency; override per instance with `FirecrawlProvider(extract_workers=...)`). Scrape request: `url`, `formats`, `onlyMainContent` (default true), `maxAge` (ms, default 172800000), `timeout` (ms, 1000-300000, default 60000), `waitFor`, `mobile`, `proxy` (`basic`/`enhanced`/`auto`), `blockAds`, `removeBase64Images`, `zeroDataRetention`. Response: `{success, data:{markdown, html, ..., metadata{title, sourceURL, url, statusCode, contentType, numPages, error, ...}, warning}}`. No cost or ID on a URL scrape (`scrape_id` and `creditsCost` exist only on the Alexandria variant).
Per-URL failure = a raised error (timeout, 408, 5xx), `success: false`, `metadata.error` set, or a captured error page (`metadata.statusCode >= 400`): -> `failed`. 401/403, 402 and 429 raise for the whole call. Aggregate `usage`: `latency_s` = total wall clock, `request_id = None`, per-URL scrape details in extras, per-URL bodies in `raw["scrapes"]`.

## Usage and cost
- Search: `creditsUsed` (integer credits) x price table. Billing: 2 credits per 10 results, rounded up; each scraped result adds scrape credits.
- Extract: scrape returns no cost. Estimate = 1 credit per **returned document** (Firecrawl bills documents, including captured 403/404 pages; a scrape that returns nothing costs 0), +1 per document with `zeroDataRetention`, +1 per PDF page (`metadata.numPages` when `contentType` is PDF), `exact=false`. Other options (JSON format, `redactPII`, ...) are not curated.
- Credit price: pay-as-you-go is sold in 5 USD increments whose credits depend on the plan: Hobby 1,000 ($0.005), Standard 2,000 ($0.0025), Growth 2,500 ($0.002), Scale 5,000 ($0.001). The table uses **$0.005** (Hobby, the highest self-serve rate). Source: https://docs.firecrawl.dev/billing.md, collected 2026-09-27.
- Account usage `GET /v2/team/credit-usage` exists (not used in v1).

## Errors
Codes 400, 401, 402, 403, 404, 408, 409, 413, 422, 429, 500, 502, 503. Body `{success:false, error, details?}`, some with `code` (for example `UNKNOWN_ERROR`); the 429 example omits `success`. `Retry-After` (seconds) on 429 "when available".

## Quirks
Sync search, async batch: v1 deliberately avoids batch. `limit` applies per source. Team-wide concurrency limit (a 429 `Concurrency limit reached` counts as a rate limit). The SDK's default HTTP timeout (30 s) is shorter than Firecrawl's default scrape timeout (60 s); slow pages surface as per-URL timeouts unless the caller raises `SearchClient(timeout=...)`.

## Fixtures
Search example from the Search feature guide (`...` placeholders removed; `creditsUsed` and `id` added in tests), the v1-shaped scraped-content example, the scrape example from the Scrape feature guide, the 401 body from the errors page, and 402/429/500 bodies from the OpenAPI schema examples. Stored in `tests/providers/firecrawl/fixtures/`.

## Sources
https://docs.firecrawl.dev/api-reference/endpoint/search.md
https://docs.firecrawl.dev/api-reference/endpoint/scrape.md
https://docs.firecrawl.dev/features/search.md and https://docs.firecrawl.dev/features/scrape.md (response examples)
https://docs.firecrawl.dev/billing.md
https://docs.firecrawl.dev/api-reference/errors.md

Verified 2026-09-27: credit price (plan-dependent, reference chosen), string `formats`, no cost or ID on scrape, failed-page billing, `Retry-After` on 429.

Live run 2026-12-05 (`tests/live`): search and extract passed. Search with content for 3 results returned `creditsUsed: 4`. A 404 URL comes back as a captured document and lands in `failed` as `Not Found`, billed 1 credit per the docs. The scrape body carries no request ID.

UNVERIFIED: env var name on the API pages, whether `highlights: true` changes `description` or costs extra, whether a PDF page count is billed on top of the base credit exactly as documented.
