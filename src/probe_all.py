"""Stage 3 runner: Execute live non-invasive HTTP probes across all 100 apps into /data/probes/."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from src.cache import DiskCache
from src.discovery import build_candidate_urls, get_api_base_candidate
from src.parser import load_apps_csv
from src.prober import probe_app


async def main() -> None:
    root = Path(__file__).resolve().parent.parent
    cache = DiskCache(root / "cache")
    probes_dir = root / "data" / "probes"
    pass1_by_id = {
        r["id"]: r
        for r in json.loads((root / "data" / "results_pass1.json").read_text(encoding="utf-8"))
    }
    apps = load_apps_csv(root / "apps.csv")
    sem = asyncio.Semaphore(10)

    async def run_one(row: dict) -> dict:
        aid = row["id"]
        p1 = pass1_by_id.get(aid, {})
        ev_urls = [e["url"] for e in p1.get("evidence", [])]
        cand_urls = build_candidate_urls(row["app"], row["hint"])
        api_base = get_api_base_candidate(row["app"], row["hint"])
        async with sem:
            return await probe_app(
                app_id=aid,
                app_name=row["app"],
                candidate_origins=ev_urls[:2] + cand_urls[:2],
                api_base_url=api_base,
                cache=cache,
                probes_dir=probes_dir,
                offline=False,
            )

    probes = await asyncio.gather(*(run_one(a) for a in apps))
    openapi_hits = sum(1 for p in probes if any(x.get("is_openapi_spec") for x in p["openapi_probes"]))
    wk_hits = sum(1 for p in probes if any(x.get("is_oauth_metadata") for x in p["wellknown_probes"]))
    www_hits = sum(1 for p in probes if (p.get("unauth_api_probe") or {}).get("www_authenticate"))
    mcp_hits = sum(1 for p in probes if p.get("github_mcp_repos"))
    print(f"Probed {len(probes)} apps -> OpenAPI hits: {openapi_hits}, .well-known OAuth hits: {wk_hits}, WWW-Authenticate hits: {www_hits}, GitHub MCP hits: {mcp_hits}")


if __name__ == "__main__":
    asyncio.run(main())
