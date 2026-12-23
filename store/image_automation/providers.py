"""Pluggable image search provider layer (SerpApi Google Images by default)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import logging
import time
from urllib.parse import urlparse

from django.conf import settings
import requests

logger = logging.getLogger(__name__)


class ImageSearchError(Exception):
    """Base error raised by image search providers."""


class ConfigurationError(ImageSearchError):
    """Raised when required provider API credentials are missing or invalid."""


class RateLimitError(ImageSearchError):
    """Raised when the upstream API rate-limits requests."""


@dataclass
class ImageSearchCandidate:
    """Normalized candidate returned by any image search provider."""

    url: str
    title: str = ''
    source_url: str = ''
    source_domain: str = ''
    thumbnail_url: str = ''
    width: int = 0
    height: int = 0
    position: int = 0
    provider: str = 'serpapi'
    raw: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.source_domain:
            target = self.source_url or self.url
            try:
                host = (urlparse(target).hostname or '').lower()
                self.source_domain = host.removeprefix('www.')
            except Exception:
                self.source_domain = ''


class BaseImageSearchProvider(ABC):
    """Abstract interface allowing alternative image search backends later."""

    name: str = 'base'

    @abstractmethod
    def is_configured(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def search(self, query: str, num_results: int = 20) -> list[ImageSearchCandidate]:
        raise NotImplementedError


class SerpApiImageProvider(BaseImageSearchProvider):
    """Google Images discovery provider backed by SerpApi."""

    name = 'serpapi'
    endpoint = 'https://serpapi.com/search.json'

    def __init__(
        self,
        api_key: str | None = None,
        timeout: int | None = None,
        max_retries: int = 3,
        backoff_base: float = 1.5,
    ):
        self.api_key = (api_key if api_key is not None else getattr(settings, 'SERPAPI_API_KEY', '')).strip()
        self.timeout = int(timeout or getattr(settings, 'IMAGE_DOWNLOAD_TIMEOUT', 20))
        self.max_retries = max_retries
        self.backoff_base = backoff_base

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def search(self, query: str, num_results: int = 20) -> list[ImageSearchCandidate]:
        if not self.api_key:
            raise ConfigurationError(
                'SERPAPI_API_KEY is not configured. Add SERPAPI_API_KEY=<your_key> to your '
                '.env file or environment variables before running image automation.'
            )

        params = {
            'engine': 'google_images',
            'q': query,
            'api_key': self.api_key,
            'hl': 'en',
            'gl': 'in',
            'safe': 'active',
            'ijn': '0',
        }

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = requests.get(self.endpoint, params=params, timeout=self.timeout)
                if response.status_code == 429:
                    last_exc = RateLimitError('SerpApi rate limit exceeded (HTTP 429).')
                    if attempt < self.max_retries:
                        wait = self.backoff_base ** attempt
                        logger.warning('SerpApi 429 on "%s"; retrying in %.1fs (%d/%d)', query, wait, attempt, self.max_retries)
                        time.sleep(wait)
                        continue
                    raise last_exc
                if response.status_code in (401, 403):
                    raise ConfigurationError(f'SerpApi authentication failed (HTTP {response.status_code}). Check SERPAPI_API_KEY.')
                if response.status_code >= 500:
                    last_exc = ImageSearchError(f'SerpApi server error (HTTP {response.status_code}).')
                    if attempt < self.max_retries:
                        time.sleep(self.backoff_base ** attempt)
                        continue
                    raise last_exc
                response.raise_for_status()
                payload = response.json()
                if 'error' in payload:
                    err_msg = str(payload['error'])
                    if 'invalid api key' in err_msg.lower():
                        raise ConfigurationError(f'SerpApi error: {err_msg}')
                    if 'rate limit' in err_msg.lower() or 'searches left' in err_msg.lower():
                        raise RateLimitError(f'SerpApi quota/rate limit error: {err_msg}')
                    raise ImageSearchError(f'SerpApi error: {err_msg}')

                raw_results = payload.get('images_results') or []
                candidates: list[ImageSearchCandidate] = []
                for idx, item in enumerate(raw_results[:num_results], start=1):
                    img_url = (item.get('original') or '').strip()
                    if not img_url or not img_url.startswith(('http://', 'https://')):
                        continue
                    source_url = (item.get('link') or '').strip()
                    width = int(item.get('original_width') or 0)
                    height = int(item.get('original_height') or 0)
                    candidates.append(
                        ImageSearchCandidate(
                            url=img_url,
                            title=(item.get('title') or '').strip(),
                            source_url=source_url,
                            thumbnail_url=(item.get('thumbnail') or '').strip(),
                            width=width,
                            height=height,
                            position=int(item.get('position') or idx),
                            provider=self.name,
                            raw=item,
                        )
                    )
                return candidates
            except (ConfigurationError, RateLimitError):
                raise
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    wait = self.backoff_base ** attempt
                    logger.warning('Network error querying SerpApi for "%s": %s (retry %d/%d)', query, exc, attempt, self.max_retries)
                    time.sleep(wait)
                    continue
                raise ImageSearchError(f'Network error contacting SerpApi: {exc}') from exc
            except requests.RequestException as exc:
                raise ImageSearchError(f'SerpApi request failed: {exc}') from exc

        raise ImageSearchError(f'SerpApi search failed after retries: {last_exc}')


PROVIDER_REGISTRY: dict[str, type[BaseImageSearchProvider]] = {
    'serpapi': SerpApiImageProvider,
}


def get_image_search_provider(provider_name: str | None = None, **kwargs) -> BaseImageSearchProvider:
    """Instantiate the configured image search provider."""
    name = (provider_name or getattr(settings, 'IMAGE_SEARCH_PROVIDER', 'serpapi') or 'serpapi').strip().lower()
    provider_cls = PROVIDER_REGISTRY.get(name)
    if not provider_cls:
        supported = ', '.join(sorted(PROVIDER_REGISTRY.keys()))
        raise ConfigurationError(f'Unknown IMAGE_SEARCH_PROVIDER "{name}". Supported providers: {supported}.')
    return provider_cls(**kwargs)
