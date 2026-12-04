import json
import logging
import threading
from pathlib import Path

import httpx
import pytest

from unified_ai_search.client import SearchClient
from unified_ai_search.enums import Provider
from unified_ai_search.errors import (
    AuthenticationError,
    ProviderAPIError,
    RateLimitError,
)
from unified_ai_search.models import ExtractRequest, SearchRequest
from unified_ai_search.providers.firecrawl import FirecrawlProvider
from unified_ai_search.registry import PROVIDER_REGISTRY

FIXTURES = Path(__file__).parent / "fixtures"
KEY = "fc-test-only-secret"
SEARCH_URL = "https://api.firecrawl.dev/v2/search"
SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"
HOME = "https://firecrawl.dev"
BAD = "https://example.com/broken"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def sent_json(router):
    return json.loads(router.calls.last.request.content)


def search_body(credits=2, id_="search-123"):
    body = fixture("search.json")
    body["creditsUsed"] = credits
    body["id"] = id_
    return body


def scrape_ok(url, **metadata):
    body = fixture("scrape.json")
    body["data"]["metadata"]["sourceURL"] = url
    body["data"]["metadata"].update(metadata)
    return body


def route_scrapes(router, responses):
    """Answer each single-URL scrape by its `url`; values are responses or errors."""

    def handler(request):
        outcome = responses[json.loads(request.content)["url"]]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return router.post(SCRAPE_URL).mock(side_effect=handler)


@pytest.fixture
def provider():
    with FirecrawlProvider(api_key=KEY) as instance:
        yield instance


def test_registered_with_documented_constants():
    assert PROVIDER_REGISTRY[Provider.FIRECRAWL] is FirecrawlProvider
    assert FirecrawlProvider.PROVIDER is Provider.FIRECRAWL
    assert FirecrawlProvider.ENV_VAR == "FIRECRAWL_API_KEY"
    assert FirecrawlProvider.BASE_URL == "https://api.firecrawl.dev"
    assert FirecrawlProvider.MAX_RESULTS_CAP == 100
    assert FirecrawlProvider.EXTRACT_WORKERS == 2


def test_bearer_auth(provider, respx_mock):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body())
    provider.search(SearchRequest(query="q"))
    assert respx_mock.calls.last.request.headers["Authorization"] == f"Bearer {KEY}"


# Search request mapping


def test_minimal_search_payload(provider, respx_mock):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body())
    provider.search(SearchRequest(query="firecrawl", max_results=7))
    assert sent_json(respx_mock) == {"query": "firecrawl", "limit": 7}


def test_include_content_requests_markdown_scrape(provider, respx_mock):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body())
    provider.search(SearchRequest(query="q", include_content=True))
    assert sent_json(respx_mock)["scrapeOptions"] == {"formats": ["markdown"]}


def test_domains_are_camel_case(provider, respx_mock):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body())
    provider.search(SearchRequest(query="q", include_domains=["firecrawl.dev"]))
    assert sent_json(respx_mock)["includeDomains"] == ["firecrawl.dev"]
    provider.search(SearchRequest(query="q", exclude_domains=["reddit.com"]))
    assert sent_json(respx_mock)["excludeDomains"] == ["reddit.com"]


def test_both_domain_lists_send_include_only(provider, respx_mock, caplog):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body())
    with caplog.at_level(logging.WARNING, logger="unified_ai_search"):
        provider.search(
            SearchRequest(
                query="q", include_domains=["a.com"], exclude_domains=["b.com"]
            )
        )
    body = sent_json(respx_mock)
    assert body["includeDomains"] == ["a.com"]
    assert "excludeDomains" not in body
    assert "exclude_domains" in caplog.text


def test_client_clamps_limit_to_documented_cap(respx_mock, caplog):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body())
    with SearchClient("firecrawl", api_key=KEY) as client:
        with caplog.at_level(logging.WARNING, logger="unified_ai_search"):
            client.search("q", max_results=500)
    assert sent_json(respx_mock)["limit"] == 100
    assert "from 500 to 100" in caplog.text


# Search kwargs


def test_curated_search_kwargs(respx_mock, caplog):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body())
    with SearchClient("firecrawl", api_key=KEY) as client:
        with caplog.at_level(logging.WARNING, logger="unified_ai_search"):
            client.search(
                "q",
                sources=["web", "news"],
                categories=["research", "pdf"],
                tbs="qdr:w",
                location="San Francisco,California,United States",
                country="US",
                timeout=30000,
                safe=True,
                highlights=False,
                ignoreInvalidURLs=True,
                enterprise=["zdr"],
                limit=3,
                scrapeOptions={"formats": ["html"]},
            )
    body = sent_json(respx_mock)
    assert body["sources"] == ["web", "news"]
    assert body["categories"] == [{"type": "research"}, {"type": "pdf"}]
    assert body["tbs"] == "qdr:w"
    assert body["location"] == "San Francisco,California,United States"
    assert body["country"] == "US"
    assert body["timeout"] == 30000
    assert body["safe"] is True
    assert body["highlights"] is False
    assert body["ignoreInvalidURLs"] is True
    assert body["limit"] == 10
    assert "enterprise" not in body
    assert "scrapeOptions" not in body
    assert "enterprise" in caplog.text
    assert caplog.text.count("normalized parameter wins") == 2


def test_invalid_source_dropped(respx_mock, caplog):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body())
    with SearchClient("firecrawl", api_key=KEY) as client:
        with caplog.at_level(logging.WARNING, logger="unified_ai_search"):
            client.search("q", sources=["alexandria"])
    assert "sources" not in sent_json(respx_mock)
    assert "sources" in caplog.text


# Search response mapping


def test_search_response_mapping(provider, respx_mock):
    body = search_body()
    respx_mock.post(SEARCH_URL).respond(200, json=body)
    response = provider.search(SearchRequest(query="firecrawl"))
    web = body["data"]["web"]
    assert response.provider is Provider.FIRECRAWL
    assert response.raw == body
    assert [r.url for r in response.results] == [w["url"] for w in web]
    first = response.results[0]
    assert first.title == web[0]["title"]
    assert first.snippet == web[0]["description"]
    assert first.content is None
    assert first.score is None
    assert first.published_date is None
    assert first.extras == {"position": 1}
    assert response.extras["news"] == body["data"]["news"]
    assert response.extras["images"] == body["data"]["images"]
    assert response.usage.request_id == "search-123"


def test_warning_goes_to_extras(provider, respx_mock):
    body = search_body()
    body["warning"] = "Some tool discovery results are unavailable."
    respx_mock.post(SEARCH_URL).respond(200, json=body)
    extras = provider.search(SearchRequest(query="q")).extras
    assert extras["warning"] == "Some tool discovery results are unavailable."


def test_scraped_result_from_docs_v1_list_shape(provider, respx_mock):
    # The docs "Response with Scraped Content" example still uses the v1 list shape.
    body = fixture("search_scraped_v1_shape.json")
    respx_mock.post(SEARCH_URL).respond(200, json=body)
    [result] = provider.search(SearchRequest(query="q", include_content=True)).results
    item = body["data"][0]
    assert result.url == "https://firecrawl.dev/"
    assert result.content == item["markdown"]
    assert result.extras["metadata"] == item["metadata"]
    assert result.extras["links"] == item["links"]


def test_markdown_ignored_unless_content_requested(provider, respx_mock):
    body = search_body()
    body["data"]["web"][0]["markdown"] = "# page"
    respx_mock.post(SEARCH_URL).respond(200, json=body)
    assert provider.search(SearchRequest(query="q")).results[0].content is None


def test_search_cost_from_credits_used(provider, respx_mock):
    respx_mock.post(SEARCH_URL).respond(200, json=search_body(credits=4))
    reported = provider.search(SearchRequest(query="q")).usage.reported
    assert reported.unit == "usd"
    assert reported.amount == pytest.approx(4 * 0.005)
    assert reported.exact is False
    assert reported.detail == {
        "credits": 4,
        "usd_per_credit": 0.005,
        "price_source": "https://docs.firecrawl.dev/billing",
    }


def test_missing_credits_reports_none(provider, respx_mock):
    body = search_body()
    del body["creditsUsed"]
    respx_mock.post(SEARCH_URL).respond(200, json=body)
    assert provider.search(SearchRequest(query="q")).usage.reported is None


# Extract: concurrent single-URL scrapes


def test_each_url_is_one_scrape_request(provider, respx_mock):
    route = route_scrapes(
        respx_mock,
        {
            HOME: httpx.Response(200, json=scrape_ok(HOME)),
            BAD: httpx.Response(200, json=scrape_ok(BAD)),
        },
    )
    provider.extract(
        ExtractRequest(urls=[HOME, BAD], provider_kwargs={"onlyMainContent": False})
    )
    payloads = sorted(
        (json.loads(call.request.content) for call in route.calls),
        key=lambda p: p["url"],
    )
    assert payloads == [
        {"url": BAD, "formats": ["markdown"], "onlyMainContent": False},
        {"url": HOME, "formats": ["markdown"], "onlyMainContent": False},
    ]


def test_extract_success_mapping(provider, respx_mock):
    route_scrapes(respx_mock, {HOME: httpx.Response(200, json=scrape_ok(HOME))})
    response = provider.extract(ExtractRequest(urls=[HOME]))
    [result] = response.results
    data = fixture("scrape.json")["data"]
    assert result.url == HOME
    assert result.title == "Home - Firecrawl"
    assert result.content == data["markdown"]
    assert result.extras["metadata"]["ogSiteName"] == "Firecrawl"
    assert response.failed == []
    assert response.usage.request_id is None
    assert response.raw["scrapes"][0]["url"] == HOME
    assert response.raw["scrapes"][0]["body"]["data"]["markdown"] == data["markdown"]


def test_results_keep_request_order(provider, respx_mock):
    urls = [f"https://example.com/{i}" for i in range(8)]
    route_scrapes(respx_mock, {u: httpx.Response(200, json=scrape_ok(u)) for u in urls})
    response = provider.extract(ExtractRequest(urls=urls))
    assert [r.url for r in response.results] == urls


def _peak_concurrency(respx_mock, **kwargs):
    active, peak, lock = 0, 0, threading.Lock()
    release = threading.Event()

    def handler(request):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        release.wait(0.05)
        with lock:
            active -= 1
        return httpx.Response(200, json=scrape_ok(json.loads(request.content)["url"]))

    respx_mock.post(SCRAPE_URL).mock(side_effect=handler)
    urls = [f"https://example.com/{i}" for i in range(12)]
    with FirecrawlProvider(api_key=KEY, **kwargs) as instance:
        response = instance.extract(ExtractRequest(urls=urls))
    assert len(response.results) == 12
    return peak


def test_extract_workers_override_raises_the_bound(respx_mock):
    peak = _peak_concurrency(respx_mock, extract_workers=5)
    assert 2 < peak <= 5


@pytest.mark.parametrize("bad", [0, -1])
def test_extract_workers_must_be_positive(bad):
    with pytest.raises(ValueError, match="extract_workers"):
        FirecrawlProvider(api_key=KEY, extract_workers=bad)


def test_pool_is_bounded(respx_mock):
    active, peak, lock = 0, 0, threading.Lock()
    release = threading.Event()

    def handler(request):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        release.wait(0.05)
        with lock:
            active -= 1
        return httpx.Response(200, json=scrape_ok(json.loads(request.content)["url"]))

    respx_mock.post(SCRAPE_URL).mock(side_effect=handler)
    urls = [f"https://example.com/{i}" for i in range(12)]
    with FirecrawlProvider(api_key=KEY) as instance:
        response = instance.extract(ExtractRequest(urls=urls))
    assert len(response.results) == 12
    assert 1 < peak <= FirecrawlProvider.EXTRACT_WORKERS


@pytest.mark.parametrize(
    "outcome,error",
    [
        (
            httpx.Response(200, json=scrape_ok(BAD, error="Page failed to load")),
            "Page failed to load",
        ),
        (httpx.Response(200, json=scrape_ok(BAD, statusCode=404)), "HTTP 404"),
        (
            httpx.Response(200, json={"success": False, "error": "Could not scrape"}),
            "Could not scrape",
        ),
        (
            httpx.Response(408, json={"success": False, "error": "Request Timeout"}),
            "firecrawl: Request Timeout",
        ),
        (
            httpx.Response(500, json=fixture("error_500.json")),
            "firecrawl: An unexpected error",
        ),
        (httpx.ReadTimeout("slow"), "firecrawl request timed out"),
    ],
)
def test_per_url_failures(provider, respx_mock, caplog, outcome, error):
    route_scrapes(
        respx_mock, {HOME: httpx.Response(200, json=scrape_ok(HOME)), BAD: outcome}
    )
    with caplog.at_level(logging.WARNING, logger="unified_ai_search"):
        response = provider.extract(ExtractRequest(urls=[HOME, BAD]))
    assert [r.url for r in response.results] == [HOME]
    [failed] = response.failed
    assert failed.url == BAD
    assert error in failed.error
    assert "partial_extract_failures=1" in caplog.text


def test_empty_markdown_is_a_failure(provider, respx_mock):
    body = scrape_ok(HOME)
    body["data"]["markdown"] = ""
    route_scrapes(respx_mock, {HOME: httpx.Response(200, json=body)})
    response = provider.extract(ExtractRequest(urls=[HOME]))
    assert [(f.url, f.error) for f in response.failed] == [(HOME, "empty content")]


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (401, fixture("error_401.json"), AuthenticationError),
        (402, fixture("error_402.json"), ProviderAPIError),
    ],
)
def test_account_level_errors_fail_the_whole_call(
    provider, respx_mock, status, body, expected
):
    # 401 and 402 would fail on every URL identically, so they raise rather
    # than silently discarding a batch of otherwise-successful scrapes.
    route_scrapes(
        respx_mock,
        {
            HOME: httpx.Response(200, json=scrape_ok(HOME)),
            BAD: httpx.Response(status, json=body),
        },
    )
    with pytest.raises(expected):
        provider.extract(ExtractRequest(urls=[HOME, BAD]))


def test_429_is_a_per_url_failure_not_a_whole_call_failure(provider, respx_mock):
    # Unlike 401/402, a 429 can hit one URL in the batch and not another
    # (rate or concurrency limits), so the other scrapes are not discarded.
    route_scrapes(
        respx_mock,
        {
            HOME: httpx.Response(200, json=scrape_ok(HOME)),
            BAD: httpx.Response(
                429, json=fixture("error_429.json"), headers={"Retry-After": "7"}
            ),
        },
    )
    response = provider.extract(ExtractRequest(urls=[HOME, BAD]))
    assert [r.url for r in response.results] == [HOME]
    [failed] = response.failed
    assert failed.url == BAD
    assert "rate limit" in failed.error.lower()
    [bad_detail] = [s for s in response.extras["scrapes"] if s["url"] == BAD]
    assert bad_detail["retry_after"] == 7


def test_extract_usage_and_cost(provider, respx_mock):
    route_scrapes(
        respx_mock,
        {
            HOME: httpx.Response(200, json=scrape_ok(HOME)),
            BAD: httpx.Response(200, json=scrape_ok(BAD, statusCode=404)),
            "https://example.com/gone": httpx.ReadTimeout("slow"),
        },
    )
    response = provider.extract(
        ExtractRequest(urls=[HOME, BAD, "https://example.com/gone"])
    )
    usage = response.usage
    assert usage.result_count == 1
    assert usage.latency_s >= 0
    # Firecrawl bills every returned document, a captured 404 page included.
    assert usage.reported.amount == pytest.approx(2 * 0.005)
    assert usage.reported.exact is False
    assert usage.reported.detail["documents"] == 2
    assert usage.reported.detail["credits"] == 2
    statuses = {s["url"]: s for s in response.extras["scrapes"]}
    assert statuses[HOME]["status_code"] == 200
    assert statuses[BAD]["page_status_code"] == 404
    assert statuses["https://example.com/gone"]["status_code"] is None


def test_zero_data_retention_and_pdf_pages_add_credits(provider, respx_mock):
    pdf = scrape_ok(HOME, contentType="application/pdf", numPages=3)
    route_scrapes(respx_mock, {HOME: httpx.Response(200, json=pdf)})
    reported = provider.extract(
        ExtractRequest(urls=[HOME], provider_kwargs={"zeroDataRetention": True})
    ).usage.reported
    assert reported.detail["credits"] == 1 + 1 + 3
    assert reported.amount == pytest.approx(5 * 0.005)


def test_extract_kwargs(respx_mock, caplog):
    route_scrapes(respx_mock, {HOME: httpx.Response(200, json=scrape_ok(HOME))})
    with SearchClient("firecrawl", api_key=KEY) as client:
        with caplog.at_level(logging.WARNING, logger="unified_ai_search"):
            client.extract(
                [HOME],
                maxAge=0,
                timeout=500,
                waitFor=1000,
                proxy="enhanced",
                mobile=True,
                formats=["html"],
                url="https://evil.example",
                actions=[{"type": "click"}],
            )
    body = sent_json(respx_mock)
    assert body == {
        "url": HOME,
        "formats": ["markdown"],
        "maxAge": 0,
        "waitFor": 1000,
        "proxy": "enhanced",
        "mobile": True,
    }
    assert caplog.text.count("normalized parameter wins") == 2
    for dropped in ("timeout", "actions"):
        assert dropped in caplog.text


# Errors (search)


@pytest.mark.parametrize(
    "status,name,expected,message",
    [
        (
            401,
            "error_401.json",
            AuthenticationError,
            "firecrawl: Unauthorized: Invalid",
        ),
        (402, "error_402.json", ProviderAPIError, "firecrawl: Payment required"),
        (429, "error_429.json", RateLimitError, "firecrawl: Request rate limit"),
        (500, "error_500.json", ProviderAPIError, "firecrawl: An unexpected error"),
    ],
)
def test_search_errors(provider, respx_mock, status, name, expected, message):
    respx_mock.post(SEARCH_URL).respond(status, json=fixture(name))
    with pytest.raises(expected, match=message) as caught:
        provider.search(SearchRequest(query="q"))
    if isinstance(caught.value, ProviderAPIError):
        assert caught.value.status_code == status
        assert caught.value.body == fixture(name)


def test_non_json_error_falls_back(provider, respx_mock):
    respx_mock.post(SEARCH_URL).respond(502, text="Bad Gateway")
    with pytest.raises(ProviderAPIError, match="firecrawl returned HTTP 502"):
        provider.search(SearchRequest(query="q"))
