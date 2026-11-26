"""Timestamped disk cache for fetched pages and HTTP probe results."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def url_cache_key(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class _VisibleTextExtractor(HTMLParser):
    """Lightweight stdlib HTML-to-text extractor skipping script/style/noscript."""

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript", "svg"} and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag.lower() in {"p", "div", "li", "h1", "h2", "h3", "h4", "tr", "br", "section"}:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            stripped = data.strip()
            if stripped:
                self._chunks.append(stripped + " ")

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        return re.sub(r"[ \t]+", " ", re.sub(r"\n{2,}", "\n", raw)).strip()


def html_to_text(raw_body: str, content_type: str = "") -> str:
    """Convert HTML to readable plain text; keep JSON/Markdown/YAML/plain text intact."""
    ct = content_type.lower()
    if "html" in ct or raw_body.lstrip().lower().startswith(("<!doctype", "<html")):
        parser = _VisibleTextExtractor()
        try:
            parser.feed(raw_body)
            parser.close()
            return parser.get_text()
        except Exception:
            return re.sub(r"<[^>]+>", " ", raw_body)
    return raw_body


class DiskCache:
    """Persistent cache in /cache/pages/<sha256>.json plus URL index."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir
        self.pages_dir = cache_dir / "pages"
        self.pages_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = cache_dir / "index.json"
        self._index: dict[str, dict[str, Any]] = self._load_index()

    def _load_index(self) -> dict[str, dict[str, Any]]:
        if self.index_path.exists():
            try:
                return json.loads(self.index_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_index(self) -> None:
        self.index_path.write_text(
            json.dumps(self._index, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def page_path(self, url: str) -> Path:
        return self.pages_dir / f"{url_cache_key(url)}.json"

    def get(self, url: str) -> Optional[dict[str, Any]]:
        p = self.page_path(url)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def put(
        self,
        url: str,
        *,
        final_url: str,
        http_status: Optional[int],
        headers: dict[str, str],
        text: str,
        content_type: str = "",
        error: Optional[str] = None,
        robots_allowed: bool = True,
    ) -> dict[str, Any]:
        clean_text = html_to_text(text, content_type) if text else ""
        content_hash = sha256_text(clean_text or text)
        record: dict[str, Any] = {
            "url": url,
            "final_url": final_url,
            "http_status": http_status,
            "content_type": content_type,
            "headers": {k.lower(): v for k, v in headers.items()},
            "fetched_at": utc_now_iso(),
            "content_hash": content_hash,
            "raw_len": len(text),
            "text_len": len(clean_text),
            "text": clean_text[:200_000],
            "error": error,
            "robots_allowed": robots_allowed,
        }
        p = self.page_path(url)
        p.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        self._index[url] = {
            "file": str(p.relative_to(self.cache_dir)).replace("\\", "/"),
            "http_status": http_status,
            "fetched_at": record["fetched_at"],
            "content_hash": content_hash,
            "error": error,
        }
        self._save_index()
        return record

    def has_200(self, url: str) -> bool:
        entry = self.get(url)
        return bool(entry and entry.get("http_status") == 200)

    def verify_snippet_in_cache(self, url: str, snippet: str) -> Optional[dict[str, Any]]:
        """Verify url was fetched with HTTP 200 and normalized snippet exists in cached text."""
        entry = self.get(url)
        if not entry or entry.get("http_status") != 200:
            return None
        haystack = " ".join((entry.get("text") or "").lower().split())
        needle = " ".join(snippet.lower().split())
        if not needle or needle not in haystack:
            return None
        return entry
