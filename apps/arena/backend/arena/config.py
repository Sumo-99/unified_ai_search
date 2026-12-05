"""Runtime settings, read from environment variables.

ARENA_DB                       SQLite file path (default: arena.db next to the cwd)
ARENA_PROVIDERS                comma list of providers to run (default: all)
ARENA_MAX_RESULTS              results requested per provider (default: 10)
ARENA_TIMEOUT_S                per-call timeout in seconds (default: 30)
ARENA_MONTHLY_BUDGET_USD       spend cap across all providers per calendar month
ARENA_BUDGET_USD_<PROVIDER>    spend cap for one provider per month
ARENA_CONCURRENCY_<PROVIDER>   max in-flight calls for one provider
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from unified_ai_search import Provider

# Firecrawl's Free plan allows about 2 concurrent requests.
DEFAULT_CONCURRENCY: dict[Provider, int] = {
    Provider.FIRECRAWL: 2,
    Provider.TAVILY: 4,
    Provider.EXA: 4,
    Provider.PARALLEL: 4,
    Provider.YOU: 4,
}

# Firecrawl Free = 1,000 credits a month; at the pricing table's 0.005 USD a
# credit that is 5 USD. Other providers are uncapped unless configured.
DEFAULT_PROVIDER_BUDGET_USD: dict[Provider, float] = {Provider.FIRECRAWL: 5.0}
DEFAULT_MONTHLY_BUDGET_USD = 20.0


def _float(name: str) -> float | None:
    value = os.environ.get(name)
    return float(value) if value not in (None, "") else None


@dataclass(frozen=True)
class Settings:
    db_path: str = "arena.db"
    providers: tuple[Provider, ...] = tuple(Provider)
    max_results: int = 10
    timeout_s: float = 30.0
    monthly_budget_usd: float | None = DEFAULT_MONTHLY_BUDGET_USD
    provider_budget_usd: dict[Provider, float] = field(
        default_factory=lambda: dict(DEFAULT_PROVIDER_BUDGET_USD)
    )
    concurrency: dict[Provider, int] = field(
        default_factory=lambda: dict(DEFAULT_CONCURRENCY)
    )

    @classmethod
    def from_env(cls) -> Settings:
        providers_env = os.environ.get("ARENA_PROVIDERS")
        providers = (
            tuple(Provider(p.strip()) for p in providers_env.split(",") if p.strip())
            if providers_env
            else tuple(Provider)
        )
        budgets = dict(DEFAULT_PROVIDER_BUDGET_USD)
        concurrency = dict(DEFAULT_CONCURRENCY)
        for provider in Provider:
            key = provider.value.upper()
            cap = _float(f"ARENA_BUDGET_USD_{key}")
            if cap is not None:
                budgets[provider] = cap
            limit = os.environ.get(f"ARENA_CONCURRENCY_{key}")
            if limit:
                concurrency[provider] = max(1, int(limit))
        overall = os.environ.get("ARENA_MONTHLY_BUDGET_USD")
        return cls(
            db_path=os.environ.get("ARENA_DB", "arena.db"),
            providers=providers,
            max_results=int(os.environ.get("ARENA_MAX_RESULTS", "10")),
            timeout_s=float(os.environ.get("ARENA_TIMEOUT_S", "30")),
            monthly_budget_usd=(
                DEFAULT_MONTHLY_BUDGET_USD
                if overall is None
                else (float(overall) if overall else None)
            ),
            provider_budget_usd=budgets,
            concurrency=concurrency,
        )
