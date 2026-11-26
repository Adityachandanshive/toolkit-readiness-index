"""CLI entrypoint for Toolkit Readiness Index: single app, all 100 apps, or --offline rebuild."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from src.pipeline import run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Toolkit Readiness Index Research Pipeline")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--app", type=str, help='Run pipeline for a single app name (e.g. --app "Stripe")')
    group.add_argument("--all", action="store_true", help="Run pipeline across all 100 apps in apps.csv")
    parser.add_argument("--offline", action="store_true", help="Deterministically rebuild results from /cache + /data/probes without network or LLM calls")
    parser.add_argument("--no-resume", action="store_true", help="Ignore checkpoints and re-run selected apps")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    result = asyncio.run(
        run_pipeline(
            root=root,
            app_filter=args.app,
            offline=args.offline,
            resume=not args.no_resume,
        )
    )
    print(
        json.dumps(
            {
                "status": "ok",
                "offline": args.offline,
                "app": args.app or "ALL",
                "summary": result["summary"],
                "top_3_queue": [a["app"] for a in result["top_15_build_queue"][:3]],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
