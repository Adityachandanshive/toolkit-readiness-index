"""Stage 1 runner: Discover & fetch official docs/auth/pricing pages for all 100 apps into /cache."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from src.cache import DiskCache
from src.composio_client import ComposioCatalogClient
from src.discovery import build_candidate_urls
from src.fetcher import PoliteFetcher
from src.parser import load_apps_csv


async def fetch_app_pages(
    app_row: dict,
    fetcher: PoliteFetcher,
    max_good_pages: int = 3,
    max_attempts: int = 6,
) -> dict:
    candidates = build_candidate_urls(app_row["app"], app_row["hint"])
    good_pages: list[dict] = []
    failures: list[dict] = []
    tried: set[str] = set()
    queue = list(candidates)

    while queue and len(good_pages) < max_good_pages and len(tried) < max_attempts:
        url = queue.pop(0)
        if url in tried:
            continue
        tried.add(url)
        rec = await fetcher.fetch(url)
        fail = fetcher.to_fetch_failure(rec)
        if fail is None and len((rec.get("text") or "").strip()) >= 80:
            good_pages.append(
                {
                    "url": rec["url"],
                    "final_url": rec.get("final_url", rec["url"]),
                    "http_status": rec["http_status"],
                    "fetched_at": rec["fetched_at"],
                    "content_hash": rec["content_hash"],
                    "text_len": rec.get("text_len", 0),
                }
            )
            # Discover additional auth/api/pricing links on first good page if we still need pages
            if len(good_pages) == 1 and len(queue) < 4:
                raw_text = rec.get("text", "")
                if "oauth" not in raw_text.lower()[:3000] and "api key" not in raw_text.lower()[:3000]:
                    # Don't bloat; candidates already cover docs + pricing
                    pass
        else:
            failures.append(
                {
                    "url": url,
                    "http_status": rec.get("http_status"),
                    "reason": fail.reason if fail else "empty_or_thin_page",
                    "fetched_at": rec.get("fetched_at", ""),
                }
            )

    return {
        "id": app_row["id"],
        "app": app_row["app"],
        "category": app_row["category"],
        "hint": app_row["hint"],
        "good_pages": good_pages,
        "failures": failures,
    }


async def main() -> None:
    root = Path(__file__).resolve().parent.parent
    cache = DiskCache(root / "cache")
    fetcher = PoliteFetcher(cache=cache, offline=False, delay_per_host=0.2)
    catalog = ComposioCatalogClient(cache=cache, offline=False)
    await catalog.load_catalog()

    apps = load_apps_csv(root / "apps.csv")
    sem = asyncio.Semaphore(12)

    async def bounded(row: dict) -> dict:
        async with sem:
            return await fetch_app_pages(row, fetcher)

    results = await asyncio.gather(*(bounded(a) for a in apps))
    results.sort(key=lambda x: x["id"])

    out_dir = root / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "discovery_manifest.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    zero_good = [r for r in results if not r["good_pages"]]
    print(f"Fetched manifest for {len(results)} apps. Apps with >=1 good page: {len(results) - len(zero_good)}. Apps with 0 good pages: {len(zero_good)}")
    for r in zero_good:
        print(f"  ZERO GOOD: #{r['id']} {r['app']} -> failures={[(f['url'], f['http_status'], f['reason']) for f in r['failures']]}")


if __name__ == "__main__":
    asyncio.run(main())
