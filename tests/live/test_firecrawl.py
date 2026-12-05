import pytest

from tests.live._helpers import check_extract, check_search, client_for
from unified_ai_search import Provider

pytestmark = pytest.mark.live


def test_search():
    with client_for(Provider.FIRECRAWL, "FIRECRAWL_API_KEY") as client:
        check_search(client, "firecrawl")


def test_extract():
    with client_for(Provider.FIRECRAWL, "FIRECRAWL_API_KEY") as client:
        check_extract(client, "firecrawl")
