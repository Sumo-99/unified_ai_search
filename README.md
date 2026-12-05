# unified-ai-search

A synchronous Python SDK providing one `search` / `extract` interface over
You.com, Exa, Parallel, Tavily, and Firecrawl.

**Status: pre-release (0.1.0).** All five adapters are built, pass the shared contract
suite, and passed the opt-in live tests against the real APIs on 2026-12-05.

## Table of contents

- [Roadmap](#roadmap)
- [Install](#install)
- [Quick start](#quick-start)
- [The response shape](#the-response-shape)
- [Cost](#cost)
- [Provider options](#provider-options)
- [Errors and logging](#errors-and-logging)
- [Per-provider caveats](#per-provider-caveats)
- [Open facts](#open-facts)
- [Development](#development)
- [Adding a provider](#adding-a-provider)

## Roadmap

| Stage | Scope | Status |
|---|---|---|
| 01_scaffold | Typed package and development tooling | Approved |
| 02_core | Core contracts and models | Approved |
| 03_client | Client orchestration | Approved |
| 04_adapters | Provider adapters | Approved |
| **05_hardening** | **Verification and public documentation** | **Done, awaiting human review** |

## Install

Not on PyPI yet. Install from GitHub (Python 3.10+):

```sh
uv add git+https://github.com/Sumo-99/unified_ai_search
# or
pip install git+https://github.com/Sumo-99/unified_ai_search
```

Set the key for each provider you use:

| Provider | Env var |
|---|---|
| Tavily | `TAVILY_API_KEY` |
| Exa | `EXA_API_KEY` |
| Parallel | `PARALLEL_API_KEY` |
| You.com | `YDC_API_KEY` |
| Firecrawl | `FIRECRAWL_API_KEY` |

Or pass `api_key=` to `SearchClient`; an explicit key wins over the env var. A missing key
raises `MissingAPIKeyError` at construction, before any network call.

## Quick start

```python
from unified_ai_search import Provider, SearchClient

with SearchClient(Provider.EXA) as client:  # or SearchClient("exa")
    response = client.search("what is a web search engine", max_results=5)
    for result in response.results:
        print(result.title, result.url)
    print(response.usage.reported.amount, "USD (estimate)")

    pages = client.extract(["https://en.wikipedia.org/wiki/Web_search_engine"])
    for page in pages.results:
        print(page.url, len(page.content))
    for failure in pages.failed:
        print("failed:", failure.url, failure.error)
```

`search` takes `query`, `max_results` (default 10), `include_domains`, `exclude_domains`
and `include_content` (full-page text where the provider supports it). Any other keyword
is passed to the provider if it is in that adapter's curated option model, for example
`client.search("q", search_depth="advanced")` on Tavily. Unknown or mistyped options are
dropped with a WARNING and the call still runs.

## The response shape

Every provider returns the same frozen pydantic models.

```
SearchResponse:   provider, operation="search", query, results[SearchResult], usage, extras, raw
SearchResult:     title, url, snippet|None, content|None, score|None, published_date|None, extras
ExtractResponse:  provider, operation="extract", results[ExtractResult], failed[FailedExtraction], usage, extras, raw
ExtractResult:    url, title|None, content, extras
FailedExtraction: url, error
Usage:            request_id|None, latency_s, result_count, reported: ReportedCost|None
ReportedCost:     unit="usd", amount, exact, detail
```

- `results` holds the common web results. Provider-specific data (news, images, answers,
  warnings, rate-limit headers) goes in `extras`. `raw` is the untouched provider JSON.
- `content` is real full-page text only; it is `None` when not requested or not available.
- `score` is passed through from Tavily only and is not comparable across providers.
- A URL that fails inside an extract lands in `failed`; the call raises only when the whole
  call fails (auth, balance, network).

The full field rules are in [`_shared/response-schema.md`](_shared/response-schema.md).

## Cost

`usage.reported` is always in **US dollars**, and it is always an estimate
(`exact=False`). Native units (credits, SKU counts, pages) stay in `reported.detail`.

Prices come from a static table in
[`pricing.py`](src/unified_ai_search/pricing.py). Each rate carries its source URL and the
date it was collected, and the reference is each provider's **pay-as-you-go** price. Your
plan may be cheaper (or free), so override any rate:

```python
from unified_ai_search import PricingTable, SearchClient, UnitPrice
from datetime import date

pricing = PricingTable(
    firecrawl_credit=UnitPrice(
        amount=0.0025, unit="credit", source_url="my plan", collected_on=date.today()
    )
)
client = SearchClient("firecrawl", pricing=pricing)
```

## Provider options

Adapter settings that belong to the provider rather than one call go in
`provider_options`. Today the only one is Firecrawl's extract concurrency:

```python
SearchClient("firecrawl", provider_options={"extract_workers": 5})
```

An option the adapter does not accept raises `ValueError`.

## Errors and logging

Every error inherits `SearchSDKError`; `httpx` exceptions never escape. There are no
automatic retries.

| Exception | When |
|---|---|
| `MissingAPIKeyError` | no key at construction |
| `InvalidRequestError` | bad input, raised before any network call |
| `AuthenticationError` | 401 or 403 |
| `RateLimitError` | 429 (and Tavily 432/433); `retry_after` when the header is sent |
| `ProviderAPIError` | other 4xx/5xx, transport failures, invalid JSON; carries `status_code` and `body` |
| `ProviderTimeoutError` | the HTTP timeout was hit |
| `UnsupportedOperationError` | the provider lacks the operation |

Logs go to the `unified_ai_search` logger, silent until you configure it. INFO is one
line per call (provider, operation, status, latency, cost). Keys, request bodies and
response bodies are never logged at any level.

## Per-provider caveats

| Provider | Caveat |
|---|---|
| Tavily | `max_results` is clamped to 20 (WARNING). `TAVILY_API_KEY` is this SDK's convention, not confirmed in Tavily's docs. |
| Exa | `max_results` is clamped to 100. Cost comes from Exa's own `costDollars.total`, which Exa documents as an estimate. |
| Parallel | Search returns excerpts only, so `include_content=True` is ignored with a WARNING; use `extract` for full pages. |
| You.com | Extract cannot detect missing pages: a URL that returns 404 comes back as a normal result whose content is the error page. Full-page search in the default `blend` mode reports the **upper bound** cost, with both bounds in `detail`. With both domain lists, only `include_domains` is sent (WARNING), because You.com rejects both. |
| Firecrawl | `max_results` is clamped to 100. Extract runs one scrape per URL, 2 at a time by default to fit the Free plan; raise it with `extract_workers`. Every returned page costs a credit, including error pages that land in `failed`. Firecrawl's own scrape timeout (60 s) is longer than this SDK's default HTTP timeout (30 s), so pass `timeout=90` for slow pages. With both domain lists, only `include_domains` is sent. |

## Open facts

Some provider behavior is documented loosely and can only be confirmed with real calls,
for example whether failed pages are billed on You.com and Firecrawl. These are listed in
[`_shared/todo.md`](_shared/todo.md) and marked `UNVERIFIED` in the
[provider fact sheets](_shared/providers/). The live tests print what is needed to settle
them.

## Development

This repository uses the ICM file system design for efficient agentic development
and human control: folders carry sequencing, hierarchy carries context, and files
carry state. Human review gates separate each implementation stage.

Start with [AGENTS.md](AGENTS.md) and the [build pipeline](CONTEXT.md).

```sh
uv sync
uv run pytest                  # unit and contract tests, no network
uv run pytest tests/contract   # the shared contract suite only
uv run ruff check
uv run ruff format --check
uv run mypy src
```

Live tests call the real APIs, spend a few credits each, and skip any provider whose key is
not set. See [`tests/live/CONTEXT.md`](tests/live/CONTEXT.md).

```sh
uv run pytest -m live -s
```

## Adding a provider

1. Copy [`_templates/provider-facts.md`](_templates/provider-facts.md) to
   `_shared/providers/<name>.md` and fill it from the provider's docs, with a source URL on
   every fact.
2. Add the enum value in `enums.py`, then follow
   [`stages/04_adapters/CONTEXT.md`](stages/04_adapters/CONTEXT.md): fixtures, failing
   tests, the adapter in `providers/<name>.py`, prices in `pricing.py`.
3. Register it in [`registry.py`](src/unified_ai_search/registry.py) and add a case to
   `tests/contract/cases.py`; the contract suite then covers it automatically.
