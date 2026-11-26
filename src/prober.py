"""Stage 3 HTTP Prober: OpenAPI/Swagger, .well-known OAuth/OIDC, unauthenticated API status, and MCP search."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from src.cache import DiskCache, utc_now_iso
from src.fetcher import USER_AGENT

SPEC_PATHS = [
    "/openapi.json",
    "/swagger.json",
    "/v3/api-docs",
    "/api/openapi.json",
    "/docs/openapi.json",
]

WELLKNOWN_PATHS = [
    "/.well-known/oauth-authorization-server",
    "/.well-known/openid-configuration",
]


def _base_origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


async def probe_app(
    *,
    app_id: int,
    app_name: str,
    candidate_origins: list[str],
    api_base_url: Optional[str],
    cache: DiskCache,
    probes_dir: Path,
    offline: bool = False,
) -> dict[str, Any]:
    """Run non-invasive Stage 3 probes (or load from /data/probes/<id>.json in offline mode)."""
    probes_dir.mkdir(parents=True, exist_ok=True)
    probe_file = probes_dir / f"{app_id}.json"

    if offline and probe_file.exists():
        return json.loads(probe_file.read_text(encoding="utf-8"))

    if offline:
        return {
            "app_id": app_id,
            "app": app_name,
            "probed_at": "",
            "openapi_probes": [],
            "wellknown_probes": [],
            "unauth_api_probe": None,
            "github_mcp_repos": [],
            "gate_signals": [],
        }

    openapi_probes: list[dict[str, Any]] = []
    wellknown_probes: list[dict[str, Any]] = []
    unauth_api_probe: Optional[dict[str, Any]] = None
    github_mcp_repos: list[dict[str, Any]] = []

    origins = []
    for o in candidate_origins:
        if o and o.startswith(("http://", "https://")):
            orig = _base_origin(o)
            if orig not in origins:
                origins.append(orig)
    origins = origins[:2]

    async with httpx.AsyncClient(
        timeout=8.0,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json, */*;q=0.5"},
    ) as client:
        for orig in origins:
            # 1. OpenAPI / Swagger probes
            for spath in SPEC_PATHS[:3]:
                url = orig + spath
                cached = cache.get(url)
                if cached is None:
                    try:
                        r = await client.get(url)
                        cached = cache.put(
                            url,
                            final_url=str(r.url),
                            http_status=r.status_code,
                            headers=dict(r.headers),
                            text=r.text[:200_000] if r.status_code == 200 else "",
                            content_type=r.headers.get("content-type", ""),
                        )
                    except Exception as exc:
                        cached = cache.put(
                            url,
                            final_url=url,
                            http_status=None,
                            headers={},
                            text="",
                            error=str(exc)[:100],
                        )
                is_spec = False
                if cached.get("http_status") == 200:
                    txt = (cached.get("text") or "").lstrip()
                    if any(k in txt[:1200].lower() for k in ['"openapi"', '"swagger"', "openapi:", "paths:"]):
                        is_spec = True
                openapi_probes.append(
                    {
                        "url": url,
                        "http_status": cached.get("http_status"),
                        "is_openapi_spec": is_spec,
                    }
                )
                if is_spec:
                    break

            # 2. .well-known OAuth / OIDC metadata probes
            for wpath in WELLKNOWN_PATHS:
                url = orig + wpath
                cached = cache.get(url)
                if cached is None:
                    try:
                        r = await client.get(url)
                        cached = cache.put(
                            url,
                            final_url=str(r.url),
                            http_status=r.status_code,
                            headers=dict(r.headers),
                            text=r.text[:25_000] if r.status_code == 200 else "",
                            content_type=r.headers.get("content-type", ""),
                        )
                    except Exception as exc:
                        cached = cache.put(
                            url,
                            final_url=url,
                            http_status=None,
                            headers={},
                            text="",
                            error=str(exc)[:100],
                        )
                is_oauth_meta = False
                if cached.get("http_status") == 200:
                    txt = (cached.get("text") or "").lower()
                    if "authorization_endpoint" in txt or "token_endpoint" in txt or "issuer" in txt:
                        is_oauth_meta = True
                wellknown_probes.append(
                    {
                        "url": url,
                        "http_status": cached.get("http_status"),
                        "is_oauth_metadata": is_oauth_meta,
                    }
                )

        # 3. Unauthenticated GET to documented base API endpoint
        if api_base_url and api_base_url.startswith(("http://", "https://")):
            try:
                r = await client.get(api_base_url)
                www_auth = r.headers.get("www-authenticate", "")
                unauth_api_probe = {
                    "url": api_base_url,
                    "final_url": str(r.url),
                    "http_status": r.status_code,
                    "www_authenticate": www_auth,
                    "content_type": r.headers.get("content-type", ""),
                    "probed_at": utc_now_iso(),
                }
            except Exception as exc:
                unauth_api_probe = {
                    "url": api_base_url,
                    "http_status": None,
                    "www_authenticate": "",
                    "error": str(exc)[:120],
                    "probed_at": utc_now_iso(),
                }

        # 4. GitHub public search for existing MCP server
        gh_url = f"https://api.github.com/search/repositories?q={app_name.replace(' ', '+')}+mcp+server&sort=stars&per_page=3"
        cached_gh = cache.get(gh_url)
        if cached_gh is None:
            gh_headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
            gh_token = os.getenv("GITHUB_TOKEN", "").strip()
            if gh_token:
                gh_headers["Authorization"] = f"Bearer {gh_token}"
            try:
                r = await client.get(gh_url, headers=gh_headers)
                cached_gh = cache.put(
                    gh_url,
                    final_url=str(r.url),
                    http_status=r.status_code,
                    headers=dict(r.headers),
                    text=r.text[:40_000] if r.status_code == 200 else "",
                    content_type=r.headers.get("content-type", ""),
                    error=None if r.status_code == 200 else f"http_{r.status_code}",
                )
            except Exception as exc:
                cached_gh = cache.put(
                    gh_url,
                    final_url=gh_url,
                    http_status=None,
                    headers={},
                    text="",
                    error=str(exc)[:100],
                )
        if cached_gh and cached_gh.get("http_status") == 200 and cached_gh.get("text"):
            try:
                payload = json.loads(cached_gh["text"])
                for item in (payload.get("items") or [])[:3]:
                    github_mcp_repos.append(
                        {
                            "full_name": item.get("full_name"),
                            "html_url": item.get("html_url"),
                            "stars": item.get("stargazers_count", 0),
                            "description": (item.get("description") or "")[:140],
                        }
                    )
            except Exception:
                pass

    result = {
        "app_id": app_id,
        "app": app_name,
        "probed_at": utc_now_iso(),
        "openapi_probes": openapi_probes,
        "wellknown_probes": wellknown_probes,
        "unauth_api_probe": unauth_api_probe,
        "github_mcp_repos": github_mcp_repos,
    }
    probe_file.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result
