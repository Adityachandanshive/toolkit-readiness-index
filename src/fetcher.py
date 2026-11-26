"""Async HTTP fetcher with robots.txt compliance, per-host rate limiting, and disk cache."""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from typing import Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from src.cache import DiskCache
from src.schema import FetchFailure

USER_AGENT = "ToolkitReadinessIndex/1.0 (+https://github.com/toolkit-readiness-index)"

JS_SHELL_MARKERS = [
    "enable javascript to run this app",
    "you need to enable javascript to run this app",
    "just a moment...",
    "checking your browser before accessing",
    "cf-browser-verification",
    "please enable cookies",
]


class PoliteFetcher:
    """Async fetcher that caches all responses and enforces robots.txt + domain rate limits."""

    def __init__(self, cache: DiskCache, offline: bool = False, delay_per_host: float = 0.25) -> None:
        self.cache = cache
        self.offline = offline
        self.delay_per_host = delay_per_host
        self._host_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._robots_cache: dict[str, Optional[RobotFileParser]] = {}

    async def _is_allowed_by_robots(self, client: httpx.AsyncClient, url: str) -> bool:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._robots_cache:
            robots_url = f"{origin}/robots.txt"
            cached = self.cache.get(robots_url)
            if cached is None and not self.offline:
                try:
                    resp = await client.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=6.0)
                    cached = self.cache.put(
                        robots_url,
                        final_url=str(resp.url),
                        http_status=resp.status_code,
                        headers=dict(resp.headers),
                        text=resp.text if resp.status_code == 200 else "",
                        content_type=resp.headers.get("content-type", ""),
                    )
                except Exception as exc:
                    cached = self.cache.put(
                        robots_url,
                        final_url=robots_url,
                        http_status=None,
                        headers={},
                        text="",
                        error=str(exc),
                    )
            rp: Optional[RobotFileParser] = None
            if cached and cached.get("http_status") == 200 and cached.get("text"):
                rp = RobotFileParser()
                rp.parse(cached["text"].splitlines())
            self._robots_cache[origin] = rp

        rp = self._robots_cache[origin]
        if rp is None:
            return True
        try:
            return rp.can_fetch(USER_AGENT, url)
        except Exception:
            return True

    async def fetch(self, url: str, *, force_refresh: bool = False) -> dict:
        """Fetch URL (or read from cache if cached or offline). Never throws; records errors."""
        existing = self.cache.get(url)
        if existing is not None and not force_refresh:
            return existing
        if self.offline:
            return existing or {
                "url": url,
                "final_url": url,
                "http_status": None,
                "fetched_at": "",
                "content_hash": "",
                "text": "",
                "error": "offline_cache_miss",
                "robots_allowed": True,
            }

        host = urlparse(url).netloc.lower()
        async with self._host_locks[host]:
            async with httpx.AsyncClient(
                timeout=14.0,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/json,text/plain;q=0.9,*/*;q=0.8"},
            ) as client:
                allowed = await self._is_allowed_by_robots(client, url)
                if not allowed:
                    return self.cache.put(
                        url,
                        final_url=url,
                        http_status=451,
                        headers={},
                        text="",
                        error="disallowed_by_robots_txt",
                        robots_allowed=False,
                    )
                await asyncio.sleep(self.delay_per_host)
                try:
                    resp = await client.get(url)
                    ct = resp.headers.get("content-type", "")
                    body = resp.text
                    err: Optional[str] = None
                    lower_body = body[:4000].lower()
                    if resp.status_code != 200:
                        err = f"http_{resp.status_code}"
                    elif any(marker in lower_body for marker in JS_SHELL_MARKERS) and len(body) < 20000:
                        err = "js_or_bot_gate"
                    return self.cache.put(
                        url,
                        final_url=str(resp.url),
                        http_status=resp.status_code,
                        headers=dict(resp.headers),
                        text=body,
                        content_type=ct,
                        error=err,
                        robots_allowed=True,
                    )
                except Exception as exc:
                    return self.cache.put(
                        url,
                        final_url=url,
                        http_status=None,
                        headers={},
                        text="",
                        error=f"request_error:{type(exc).__name__}:{str(exc)[:120]}",
                        robots_allowed=True,
                    )

    @staticmethod
    def to_fetch_failure(record: dict) -> Optional[FetchFailure]:
        status = record.get("http_status")
        err = record.get("error")
        if status == 200 and not err:
            return None
        reason = err or (f"http_{status}" if status is not None else "unknown_fetch_failure")
        return FetchFailure(
            url=record.get("url", ""),
            http_status=status,
            reason=reason,
            fetched_at=record.get("fetched_at") or "",
        )

    @staticmethod
    def discover_links(raw_url: str, html_or_text: str, keywords: tuple[str, ...] = ("api", "auth", "oauth", "developer", "docs", "pricing", "webhook", "openapi", "swagger", "mcp")) -> list[str]:
        """Extract same-host or doc links matching relevant keywords."""
        found: list[str] = []
        seen: set[str] = set()
        for m in re.findall(r'href=["\']([^"\'#]+)["\']', html_or_text, re.I):
            full = urljoin(raw_url, m.strip())
            if not full.startswith(("http://", "https://")):
                continue
            low = full.lower()
            if any(k in low for k in keywords) and full not in seen:
                seen.add(full)
                found.append(full)
        return found[:12]
