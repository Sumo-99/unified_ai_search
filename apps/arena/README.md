# Search Arena

A local app that sends one query to every provider the SDK supports (Tavily,
Exa, Parallel, You.com, Firecrawl) at the same time, shows the results side by
side, and records each call's latency, cost, failures and results in SQLite. A
dashboard tabulates what has been recorded. The same data is meant to feed the
routing algorithm later.

The SDK is not modified: the app wraps `SearchClient` and records around it.

```
apps/arena/
  backend/    FastAPI + SQLite (Python package `arena`)
  frontend/   Vite + React + TypeScript
```

## Run it

Set the API keys for the providers you have. A provider without a key is shown
as "No key" and skipped; nothing else breaks.

```sh
export TAVILY_API_KEY=... EXA_API_KEY=... PARALLEL_API_KEY=... \
       YDC_API_KEY=... FIRECRAWL_API_KEY=...
```

Backend (port 8000):

```sh
cd apps/arena/backend
uv sync
uv run uvicorn arena.api:app --reload
```

Frontend in dev mode (port 5173, forwards `/api` to the backend):

```sh
cd apps/arena/frontend
npm install
npm run dev
```

Or build the frontend once (`npm run build`) and the backend serves it at
http://127.0.0.1:8000.

### Batch runs

Send a set of queries through every provider and print a summary table. The
sample set has 30 queries across seven categories.

```sh
cd apps/arena/backend
uv run arena-batch queries/sample.csv --limit 5
uv run arena-batch queries/sample.csv --category news
```

Batch runs show up in the dashboard; filter them with Source = "Batch runs".

## Views

- **Compare:** type a query, see five columns of results with each provider's
  latency, cost and result count, or its error. Every run is saved and has its
  own link (`#/compare/<run id>`).
- **Dashboard:** latency (median to p95), cost per query, failure rate, a
  provider table (errors by class, cost per result, empty responses, results
  with a publish date, unique URLs, spend this month) and a URL overlap matrix.
  Filter by category and by source.
- **History:** every run, newest first; click one to reopen it.

## Spend guard

Each run costs roughly 3 to 4 cents at the SDK pricing table's rates. Before
calling a provider the runner checks this calendar month's recorded spend:

| Variable | Default | Effect |
|---|---|---|
| `ARENA_MONTHLY_BUDGET_USD` | `20` | Stop calling every provider once reached; empty = no cap |
| `ARENA_BUDGET_USD_FIRECRAWL` | `5` | Firecrawl Free plan: 1,000 credits at $0.005 |
| `ARENA_BUDGET_USD_<PROVIDER>` | none | Cap for any other provider |
| `ARENA_CONCURRENCY_<PROVIDER>` | 2 for Firecrawl, 4 otherwise | In-flight calls per provider |
| `ARENA_PROVIDERS` | all | Comma list, e.g. `tavily,exa` |
| `ARENA_MAX_RESULTS` | `10` | Results requested per provider |
| `ARENA_TIMEOUT_S` | `30` | Per-call timeout |
| `ARENA_DB` | `arena.db` | SQLite file |

A provider over its cap is recorded as "skipped", not as a failure. Costs are
the SDK's estimates (`usage.reported`), not invoices.

## What is recorded

| Table | One row per | Main fields |
|---|---|---|
| `runs` | query | query, category, source (ui or batch), params, SDK version, pricing table date |
| `calls` | provider per query | status (ok, error, skipped, unavailable), error class and message, HTTP status, retry-after, latency, request id, result count, cost and its native units, extras, raw response (zlib JSON) |
| `results` | result | rank, URL, domain, title, snippet, lengths, publish date, provider score |

The raw responses are kept so old runs can be re-normalized if the SDK changes.

## Develop

```sh
cd apps/arena/backend
uv run pytest
uv run ruff check && uv run ruff format --check
uv run mypy arena

cd ../frontend
npm run lint
npm run build
```

Tests use fake SDK clients, so they need no keys and spend nothing.
