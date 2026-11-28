"""Shared HTTP client with retries, rate limiting, UA rotation, disk cache, and Playwright fallback."""

from __future__ import annotations

import hashlib
import json
import logging
import random
import threading
import time
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger(__name__)

USER_AGENTS: tuple[str, ...] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
)


class PaywalledOrRateLimitedError(RuntimeError):
    """Raised when an upstream endpoint is paywalled, forbidden, or rate-limited."""


class DiskCache:
    """Simple JSON disk cache with per-entry TTL."""

    def __init__(self, cache_dir: str | Path) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _path_for_key(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        return self.cache_dir / f"{digest}.json"

    def get(self, key: str, ttl_minutes: int) -> Any | None:
        if ttl_minutes <= 0:
            return None
        path = self._path_for_key(key)
        with self._lock:
            if not path.exists():
                return None
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                stored_at = float(payload.get("stored_at", 0.0))
                if (time.time() - stored_at) > ttl_minutes * 60:
                    return None
                return payload.get("data")
            except (OSError, ValueError, TypeError):
                return None

    def set(self, key: str, data: Any) -> None:
        path = self._path_for_key(key)
        payload = {"stored_at": time.time(), "key": key, "data": data}
        with self._lock:
            try:
                path.write_text(json.dumps(payload, default=str), encoding="utf-8")
            except (OSError, TypeError) as exc:
                logger.debug("Failed writing cache key %s: %s", key, exc)


class RateLimiter:
    """Thread-safe per-domain minimum interval rate limiter."""

    def __init__(self, min_interval_seconds: float = 0.75) -> None:
        self.min_interval = max(0.0, min_interval_seconds)
        self._last_called: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, domain: str) -> None:
        if self.min_interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            last = self._last_called.get(domain, 0.0)
            wait_for = self.min_interval - (now - last)
            if wait_for > 0:
                time.sleep(wait_for)
            self._last_called[domain] = time.monotonic()


class ResilientHttpClient:
    """Fault-tolerant HTTP/HTML/JSON fetcher with optional Playwright fallback."""

    def __init__(
        self,
        cache_dir: str | Path = ".cache/market_data",
        timeout_seconds: int = 20,
        max_retries: int = 3,
        retry_backoff_seconds: float = 1.5,
        min_request_interval_seconds: float = 0.75,
        use_playwright_fallback: bool = True,
        playwright_headless: bool = True,
    ) -> None:
        self.cache = DiskCache(cache_dir)
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(1, max_retries)
        self.retry_backoff_seconds = retry_backoff_seconds
        self.rate_limiter = RateLimiter(min_request_interval_seconds)
        self.use_playwright_fallback = use_playwright_fallback
        self.playwright_headless = playwright_headless
        self._session = requests.Session()
        adapter = HTTPAdapter(pool_connections=10, pool_maxsize=10)
        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)

    def _headers(self, accept: str = "text/html,application/json;q=0.9,*/*;q=0.8") -> dict[str, str]:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": accept,
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
        }

    @staticmethod
    def _extract_domain(url: str) -> str:
        parts = url.split("/")
        return parts[2] if len(parts) > 2 else url

    def get_text(
        self,
        url: str,
        cache_ttl_minutes: int = 15,
        allow_playwright: bool = True,
    ) -> str:
        """Fetch raw response text with caching, rate limiting, retries, and Playwright fallback."""
        cache_key = f"text:{url}"
        cached = self.cache.get(cache_key, cache_ttl_minutes)
        if isinstance(cached, str):
            return cached

        domain = self._extract_domain(url)
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            self.rate_limiter.wait(domain)
            try:
                resp = self._session.get(
                    url,
                    headers=self._headers(),
                    timeout=self.timeout_seconds,
                )
                if resp.status_code in (401, 402):
                    raise PaywalledOrRateLimitedError(
                        f"Paywalled endpoint ({resp.status_code}) at {url}"
                    )
                if resp.status_code == 429:
                    raise PaywalledOrRateLimitedError(f"Rate-limited (429) at {url}")
                if resp.status_code == 403:
                    if allow_playwright and self.use_playwright_fallback:
                        html = self._fetch_with_playwright(url)
                        self.cache.set(cache_key, html)
                        return html
                    raise PaywalledOrRateLimitedError(f"Forbidden (403) at {url}")
                resp.raise_for_status()
                text = resp.text
                self.cache.set(cache_key, text)
                return text
            except PaywalledOrRateLimitedError:
                raise
            except requests.RequestException as exc:
                last_error = exc
                logger.debug(
                    "HTTP attempt %d/%d failed for %s: %s",
                    attempt,
                    self.max_retries,
                    url,
                    exc,
                )
                if attempt < self.max_retries:
                    time.sleep(self.retry_backoff_seconds * (2 ** (attempt - 1)))

        if allow_playwright and self.use_playwright_fallback:
            try:
                html = self._fetch_with_playwright(url)
                self.cache.set(cache_key, html)
                return html
            except Exception as pw_exc:
                last_error = pw_exc

        raise RuntimeError(f"Failed to fetch {url}: {last_error}")

    def get_json(self, url: str, cache_ttl_minutes: int = 15) -> Any:
        """Fetch JSON payload with caching, retries, and paywall handling."""
        cache_key = f"json:{url}"
        cached = self.cache.get(cache_key, cache_ttl_minutes)
        if cached is not None:
            return cached

        domain = self._extract_domain(url)
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            self.rate_limiter.wait(domain)
            try:
                resp = self._session.get(
                    url,
                    headers=self._headers(accept="application/json,text/plain,*/*"),
                    timeout=self.timeout_seconds,
                )
                if resp.status_code in (401, 402, 403, 429):
                    raise PaywalledOrRateLimitedError(
                        f"Endpoint unavailable ({resp.status_code}) at {url}"
                    )
                resp.raise_for_status()
                data = resp.json()
                self.cache.set(cache_key, data)
                return data
            except PaywalledOrRateLimitedError:
                raise
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(self.retry_backoff_seconds * (2 ** (attempt - 1)))

        raise RuntimeError(f"Failed to fetch JSON from {url}: {last_error}")

    def _fetch_with_playwright(self, url: str) -> str:
        """Render a JS-heavy or Cloudflare-protected page via headless Playwright."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError("Playwright is not installed.") from exc

        logger.debug("Falling back to Playwright for %s", url)
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=self.playwright_headless)
            try:
                context = browser.new_context(user_agent=random.choice(USER_AGENTS))
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_seconds * 1000)
                page.wait_for_timeout(1200)
                return page.content()
            finally:
                browser.close()
