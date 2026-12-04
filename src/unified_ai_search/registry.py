from .enums import Provider
from .providers.base import HttpSearchProvider
from .providers.exa import ExaProvider
from .providers.firecrawl import FirecrawlProvider
from .providers.parallel import ParallelProvider
from .providers.tavily import TavilyProvider
from .providers.you import YouProvider

# Typed to the HTTP base: the client constructs strategies with its signature.
PROVIDER_REGISTRY: dict[Provider, type[HttpSearchProvider]] = {
    Provider.TAVILY: TavilyProvider,
    Provider.EXA: ExaProvider,
    Provider.PARALLEL: ParallelProvider,
    Provider.YOU: YouProvider,
    Provider.FIRECRAWL: FirecrawlProvider,
}
