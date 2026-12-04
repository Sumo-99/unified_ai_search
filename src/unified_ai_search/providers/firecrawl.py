from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import perf_counter
from typing import Any, ClassVar, Literal

import httpx
from pydantic import Field

from ..enums import Provider
from ..errors import (
    AuthenticationError,
    ProviderAPIError,
    RateLimitError,
    SearchSDKError,
)
from ..logging import logger
from ..models import (
    ExtractRequest,
    ExtractResponse,
    ExtractResult,
    FailedExtraction,
    ReportedCost,
    SearchRequest,
    SearchResponse,
    SearchResult,
    Usage,
)
from ..pricing import PricingTable
from .base import HttpResult, HttpSearchProvider
from .options import ProviderOptions

_RESULT_EXTRAS = ("position", "metadata", "links")


class FirecrawlSearchOptions(ProviderOptions):
    sources: list[Literal["web", "news", "images"]] | None = None
    categories: list[Literal["developer", "research", "pdf"]] | None = None
    tbs: str | None = None
    location: str | None = None
    country: str | None = None
    timeout: int | None = Field(default=None, ge=1)
    safe: bool | None = None
    highlights: bool | None = None
    ignoreInvalidURLs: bool | None = None


class FirecrawlExtractOptions(ProviderOptions):
    onlyMainContent: bool | None = None
    maxAge: int | None = Field(default=None, ge=0)
    timeout: int | None = Field(default=None, ge=1000, le=300000)
    waitFor: int | None = Field(default=None, ge=0)
    mobile: bool | None = None
    proxy: Literal["basic", "enhanced", "auto"] | None = None
    blockAds: bool | None = None
    removeBase64Images: bool | None = None
    zeroDataRetention: bool | None = None


@dataclass(frozen=True)
class _Scrape:
    url: str
    result: HttpResult | None
    error: SearchSDKError | None
    latency_s: float


class FirecrawlProvider(HttpSearchProvider):
    PROVIDER = Provider.FIRECRAWL
    ENV_VAR = "FIRECRAWL_API_KEY"
    BASE_URL = "https://api.firecrawl.dev"
    MAX_RESULTS_CAP = 100
    # Free plan allows 2 concurrent requests; raise per instance on paid plans.
    EXTRACT_WORKERS: ClassVar[int] = 2
    SEARCH_OPTIONS = FirecrawlSearchOptions
    EXTRACT_OPTIONS = FirecrawlExtractOptions
    SEARCH_NORMALIZED_NAMES: ClassVar[frozenset[str]] = frozenset(
        {"limit", "includeDomains", "excludeDomains", "scrapeOptions"}
    )
    EXTRACT_NORMALIZED_NAMES: ClassVar[frozenset[str]] = frozenset({"url", "formats"})

    def __init__(
        self,
        api_key: str | None = None,
        timeout: float = 30.0,
        pricing: PricingTable | None = None,
        *,
        extract_workers: int | None = None,
    ) -> None:
        if extract_workers is not None and extract_workers < 1:
            raise ValueError("extract_workers must be at least 1")
        super().__init__(api_key=api_key, timeout=timeout, pricing=pricing)
        self.extract_workers = (
            extract_workers if extract_workers is not None else self.EXTRACT_WORKERS
        )

    def search(self, request: SearchRequest) -> SearchResponse:
        kwargs = dict(request.provider_kwargs)
        if "categories" in kwargs:
            kwargs["categories"] = [{"type": c} for c in kwargs["categories"]]
        payload: dict[str, Any] = {
            **kwargs,
            "query": request.query,
            "limit": request.max_results,
        }
        if request.include_domains:
            payload["includeDomains"] = request.include_domains
            if request.exclude_domains:
                # Firecrawl documents the two lists as mutually exclusive.
                logger.warning(
                    "provider=%s ignored exclude_domains: include_domains is set",
                    self.PROVIDER.value,
                )
        elif request.exclude_domains:
            payload["excludeDomains"] = request.exclude_domains
        if request.include_content:
            payload["scrapeOptions"] = {"formats": ["markdown"]}
        result = self._request_json(
            "POST", "/v2/search", operation="search", json=payload
        )
        body = result.body
        data = body.get("data")
        # The docs' scraped-content example still shows the v1 list shape.
        sections: dict[str, Any] = data if isinstance(data, dict) else {"web": data}
        items = [
            _search_result(item, request.include_content)
            for item in sections.get("web") or []
        ]
        extras: dict[str, Any] = {
            k: sections[k] for k in ("news", "images") if k in sections
        }
        if body.get("warning"):
            extras["warning"] = body["warning"]
        response = SearchResponse(
            provider=self.PROVIDER,
            query=request.query,
            results=items,
            usage=Usage(
                request_id=body.get("id"),
                latency_s=result.latency_s,
                result_count=len(items),
                reported=self._search_cost(body),
            ),
            extras=extras,
            raw=body,
        )
        self._log_response(response, status_code=result.status_code)
        return response

    def extract(self, request: ExtractRequest) -> ExtractResponse:
        options = dict(request.provider_kwargs)
        start = perf_counter()

        def scrape(url: str) -> _Scrape:
            began = perf_counter()
            try:
                result = self._request_json(
                    "POST",
                    "/v2/scrape",
                    operation="extract",
                    json={**options, "url": url, "formats": ["markdown"]},
                )
            except SearchSDKError as exc:
                return _Scrape(url, None, exc, perf_counter() - began)
            return _Scrape(url, result, None, perf_counter() - began)

        workers = min(self.extract_workers, len(request.urls))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            scrapes = list(pool.map(scrape, request.urls))
        wall = perf_counter() - start
        for item in scrapes:
            if item.error is not None and _fails_whole_call(item.error):
                raise item.error
        items: list[ExtractResult] = []
        failed: list[FailedExtraction] = []
        details: list[dict[str, Any]] = []
        credits = 0
        per_document = 2 if options.get("zeroDataRetention") else 1
        for item in scrapes:
            outcome = _interpret(item)
            details.append(outcome.detail)
            if outcome.billed:
                credits += per_document + outcome.pdf_pages
            if outcome.result is not None:
                items.append(outcome.result)
            else:
                failed.append(FailedExtraction(url=item.url, error=outcome.error))
        response = ExtractResponse(
            provider=self.PROVIDER,
            results=items,
            failed=failed,
            usage=Usage(
                latency_s=wall,
                result_count=len(items),
                reported=self._extract_cost(
                    credits, sum(d["document"] for d in details)
                ),
            ),
            extras={"scrapes": [_public(d) for d in details]},
            raw={
                "scrapes": [
                    {"url": s.url, "body": s.result.body if s.result else None}
                    for s in scrapes
                ]
            },
        )
        self._log_response(response)
        return response

    def _search_cost(self, body: dict[str, Any]) -> ReportedCost | None:
        credits = body.get("creditsUsed")
        price = self.pricing.firecrawl_credit
        if not isinstance(credits, int) or price.amount is None:
            return None
        return ReportedCost(
            amount=credits * price.amount,
            exact=False,
            detail={
                "credits": credits,
                "usd_per_credit": price.amount,
                "price_source": price.source_url,
            },
        )

    def _extract_cost(self, credits: int, documents: int) -> ReportedCost | None:
        price = self.pricing.firecrawl_credit
        if price.amount is None:
            return None
        # Scrape reports no cost: estimate from Firecrawl's billing rules.
        return ReportedCost(
            amount=credits * price.amount,
            exact=False,
            detail={
                "documents": documents,
                "credits": credits,
                "usd_per_credit": price.amount,
                "price_source": price.source_url,
            },
        )

    def _parse_error_message(self, response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and isinstance(body.get("error"), str):
            return f"firecrawl: {body['error']}"
        return super()._parse_error_message(response)


@dataclass(frozen=True)
class _Outcome:
    result: ExtractResult | None
    error: str
    billed: bool
    pdf_pages: int
    detail: dict[str, Any]


def _fails_whole_call(error: SearchSDKError) -> bool:
    # 401/402 would fail identically on every URL, so they raise. A 429 can
    # hit one URL and not another (rate or concurrency limits vary per call),
    # so it is a per-URL failure instead; its retry_after is kept in detail.
    if isinstance(error, AuthenticationError):
        return True
    return isinstance(error, ProviderAPIError) and error.status_code == 402


def _interpret(scrape: _Scrape) -> _Outcome:
    detail: dict[str, Any] = {
        "url": scrape.url,
        "status_code": None,
        "latency_s": scrape.latency_s,
        "document": 0,
    }
    if scrape.result is None:
        error = str(scrape.error)
        detail["status_code"] = getattr(scrape.error, "status_code", None)
        detail["error"] = error
        if isinstance(scrape.error, RateLimitError):
            detail["retry_after"] = scrape.error.retry_after
        return _Outcome(None, error, False, 0, detail)
    body = scrape.result.body
    detail["status_code"] = scrape.result.status_code
    data = body.get("data")
    if body.get("success") is False or not isinstance(data, dict):
        error = str(body.get("error") or "scrape returned no document")
        detail["error"] = error
        return _Outcome(None, error, False, 0, detail)
    # Firecrawl bills every returned document, error pages included.
    detail["document"] = 1
    metadata = data.get("metadata") or {}
    page_status = metadata.get("statusCode")
    detail["page_status_code"] = page_status
    pdf_pages = 0
    if str(metadata.get("contentType", "")).startswith("application/pdf"):
        pages = metadata.get("numPages")
        pdf_pages = pages if isinstance(pages, int) else 0
    error = ""
    if metadata.get("error"):
        error = str(metadata["error"])
    elif isinstance(page_status, int) and page_status >= 400:
        error = f"HTTP {page_status}"
    elif not data.get("markdown"):
        error = "empty content"
    if error:
        detail["error"] = error
        return _Outcome(None, error, True, pdf_pages, detail)
    result = ExtractResult(
        url=scrape.url,
        title=_first_string(metadata.get("title")),
        content=data["markdown"],
        extras={"metadata": metadata},
    )
    return _Outcome(result, "", True, pdf_pages, detail)


def _public(detail: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in detail.items() if k != "document"}


def _first_string(value: Any) -> str | None:
    if isinstance(value, list):
        value = next((v for v in value if isinstance(v, str)), None)
    return value if isinstance(value, str) else None


def _search_result(item: dict[str, Any], include_content: bool) -> SearchResult:
    extras = {k: item[k] for k in _RESULT_EXTRAS if k in item}
    return SearchResult(
        title=item.get("title") or "",
        url=item["url"],
        snippet=item.get("description"),
        content=item.get("markdown") if include_content else None,
        extras=extras,
    )
