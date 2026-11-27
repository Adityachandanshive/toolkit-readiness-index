"""CLI entrypoint for Toolkit Readiness Index: single app, all 100 apps, or --offline rebuild."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Toolkit Readiness Index Research Pipeline")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--app", type=str, help='Run pipeline for a single app name (e.g. --app "Stripe")')
    group.add_argument("--all", action="store_true", help="Run pipeline across all 100 apps in apps.csv")
    parser.add_argument("--offline", action="store_true", help="Deterministically rebuild results from /cache + /data/probes without network or LLM calls")
    parser.add_argument("--no-resume", action="store_true", help="Ignore checkpoints and re-run selected apps")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent

    # Auto-fallback: if no GEMINI_API_KEY and cached data exists, use offline mode
    offline = args.offline
    if not offline:
        from dotenv import load_dotenv
        load_dotenv(root / ".env")
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        has_cached_data = (root / "data" / "apps" / "1.json").exists()
        if not api_key and has_cached_data:
            print(
                "[INFO] No GEMINI_API_KEY found in .env — auto-switching to --offline mode "
                "(rebuilding from cached data).",
                file=sys.stderr,
            )
            offline = True
        elif not api_key:
            print(
                "[ERROR] No GEMINI_API_KEY in .env and no cached data to rebuild from.\n"
                "       Add your Gemini API key to .env:  GEMINI_API_KEY=your_key_here\n"
                "       Then re-run:  python run.py --all",
                file=sys.stderr,
            )
            sys.exit(1)

    from src.pipeline import run_pipeline

    result = asyncio.run(
        run_pipeline(
            root=root,
            app_filter=args.app,
            offline=offline,
            resume=not args.no_resume,
        )
    )
    print(
        json.dumps(
            {
                "status": "ok",
                "offline": offline,
                "app": args.app or "ALL",
                "summary": result["summary"],
                "top_3_queue": [a["app"] for a in result["top_15_build_queue"][:3]],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
