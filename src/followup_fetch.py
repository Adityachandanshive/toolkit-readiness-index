"""Targeted Stage 4 follow-up fetcher for Pass 2 adversarial verification."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlparse

from src.cache import DiskCache
from src.fetcher import PoliteFetcher

EXTRA_URLS_BY_ID: dict[int, list[str]] = {
    1: ["https://developer.salesforce.com/docs/apis", "https://help.salesforce.com/s/articleView?id=xcloud.remoteaccess_oauth_flows.htm&type=5"],
    17: ["https://www.plain.com/docs/llms.txt", "https://www.plain.com/docs"],
    24: ["https://open.larksuite.com/open-apis/"],
    25: ["https://pumble.com/help/integrations/api-integration/"],
    37: ["https://systeme.io/pricing"],
    48: ["https://gumroad.com/help/article/280-create-application-api"],
    58: ["https://raw.githubusercontent.com/sherlock-project/sherlock/main/README.md", "https://sherlockproject.xyz/"],
    60: ["https://www.clay.com/pricing", "https://docs.clay.com/en/"],
    66: ["https://neo4j.com/docs/aura/platform/api/authentication/", "https://neo4j.com/docs/http-api/current/"],
    72: ["https://airtable.com/developers/web/api/scopes", "https://airtable.com/pricing"],
    83: ["https://raw.githubusercontent.com/binance/binance-spot-api-docs/master/rest-api.md"],
    86: ["https://developer.intuit.com/app/developer/qbo/docs/develop", "https://quickbooks.intuit.com/pricing/"],
    89: ["https://docs.ramp.com/llms.txt", "https://docs.ramp.com/openapi/developer-api.json"],
    94: ["https://consensus.app/home/api/", "https://consensus.app/pricing/"],
}

MCP_REGISTRY_URLS = [
    "https://raw.githubusercontent.com/modelcontextprotocol/servers/main/README.md",
]


async def main() -> None:
    root = Path(__file__).resolve().parent.parent
    cache = DiskCache(root / "cache")
    fetcher = PoliteFetcher(cache=cache, offline=False, delay_per_host=0.2)

    # 1. Fetch official MCP servers directory
    for u in MCP_REGISTRY_URLS:
        rec = await fetcher.fetch(u)
        print("MCP registry:", u, rec.get("http_status"), rec.get("text_len"))

    # 2. Fetch /llms.txt on good developer portals where Pass 1 had needs_human or truncation
    p1 = json.loads((root / "data" / "results_pass1.json").read_text(encoding="utf-8"))
    candidate_urls: list[str] = []
    seen: set[str] = set()
    for urls in EXTRA_URLS_BY_ID.values():
        for u in urls:
            if u not in seen:
                seen.add(u)
                candidate_urls.append(u)

    for r in p1:
        if r.get("needs_human") or r.get("buildability") == "unknown":
            for ev in r.get("evidence", [])[:1]:
                p = urlparse(ev["url"])
                llms_u = f"{p.scheme}://{p.netloc}/llms.txt"
                if llms_u not in seen:
                    seen.add(llms_u)
                    candidate_urls.append(llms_u)

    sem = asyncio.Semaphore(10)

    async def fetch_one(u: str) -> tuple[str, int | None, int]:
        async with sem:
            rec = await fetcher.fetch(u)
            return u, rec.get("http_status"), rec.get("text_len", 0)

    res = await asyncio.gather(*(fetch_one(u) for u in candidate_urls))
    ok = [(u, s, l) for u, s, l in res if s == 200 and l > 120]
    print(f"Follow-up fetch: {len(ok)}/{len(res)} returned HTTP 200 with >120 chars")
    for u, s, l in ok[:25]:
        print(f"  OK ({l} chars): {u}")


if __name__ == "__main__":
    asyncio.run(main())
