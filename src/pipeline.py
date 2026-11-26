"""Resumable checkpointed pipeline orchestrator (online LLM + --offline cache rebuild)."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Optional

from src.cache import DiskCache, utc_now_iso
from src.composio_client import ComposioCatalogClient
from src.discovery import build_candidate_urls, get_api_base_candidate
from src.extractor import extract_pass1_with_llm
from src.fetcher import PoliteFetcher
from src.llm import AsyncLLMClient, LLMUnavailableError
from src.parser import load_apps_csv, parse_assignment_markdown, write_apps_csv
from src.prober import probe_app
from src.sampling import write_ground_truth_artifacts
from src.scaffold import generate_top3_scaffolds
from src.schema import AppRecord, FetchFailure
from src.scoring import build_queue, score_record
from src.verifier import apply_probe_facts, enforce_source_hierarchy, verify_pass2_with_llm


class CheckpointStore:
    """Persists per-app stage completion after every app so runs are resumable."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                return {"apps": {}}
        return {"apps": {}}

    def mark(self, app_id: int, stage: str) -> None:
        key = str(app_id)
        entry = self.data["apps"].setdefault(key, {})
        entry[stage] = utc_now_iso()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2, sort_keys=True), encoding="utf-8")

    def is_done(self, app_id: int, stage: str) -> bool:
        return stage in self.data.get("apps", {}).get(str(app_id), {})


async def run_pipeline(
    *,
    root: Path,
    app_filter: Optional[str] = None,
    offline: bool = False,
    resume: bool = True,
) -> dict[str, Any]:
    """Execute end-to-end research pipeline (or deterministic --offline rebuild from /cache)."""
    t0 = time.monotonic()
    data_dir = root / "data"
    apps_dir = data_dir / "apps"
    probes_dir = data_dir / "probes"
    apps_dir.mkdir(parents=True, exist_ok=True)
    probes_dir.mkdir(parents=True, exist_ok=True)

    apps_csv = root / "apps.csv"
    if not apps_csv.exists():
        parsed = parse_assignment_markdown(root / "ASSIGNMENT.md")
        write_apps_csv(parsed, apps_csv)
    all_apps = load_apps_csv(apps_csv)

    target_apps = (
        [a for a in all_apps if a["app"].lower() == app_filter.strip().lower()]
        if app_filter
        else all_apps
    )
    if not target_apps:
        raise ValueError(f"App '{app_filter}' not found in apps.csv")

    cache = DiskCache(root / "cache")
    catalog = ComposioCatalogClient(cache=cache, offline=offline)
    await catalog.load_catalog()

    if offline:
        return await _rebuild_from_cache(
            root=root,
            all_apps=all_apps,
            target_apps=target_apps,
            cache=cache,
            catalog=catalog,
            t0=t0,
        )

    fetcher = PoliteFetcher(cache=cache, offline=False)
    llm = AsyncLLMClient()
    if not llm.is_configured():
        raise LLMUnavailableError(
            "GEMINI_API_KEY (or configured provider key) is not set in .env. "
            "Add your key to .env for live LLM runs, or use `--offline` to rebuild from /cache + /data/probes."
        )

    checkpoints = CheckpointStore(data_dir / "checkpoints.json")
    pass1_records: dict[int, AppRecord] = {}
    pass1_file = data_dir / "results_pass1.json"
    if resume and pass1_file.exists():
        for raw in json.loads(pass1_file.read_text(encoding="utf-8")):
            rec = AppRecord.model_validate(raw)
            pass1_records[rec.id] = rec

    # Stage 1 & 2: Discover + Fetch + Pass 1 Extraction (checkpointed per app)
    for row in target_apps:
        aid = row["id"]
        if resume and checkpoints.is_done(aid, "pass1") and aid in pass1_records:
            continue
        candidates = build_candidate_urls(row["app"], row["hint"])
        good_urls: list[str] = []
        failures: list[FetchFailure] = []
        for u in candidates[:5]:
            rec = await fetcher.fetch(u)
            fail = fetcher.to_fetch_failure(rec)
            if fail is None and len((rec.get("text") or "").strip()) >= 80:
                good_urls.append(u)
            elif fail is not None:
                failures.append(fail)
            if len(good_urls) >= 3:
                break

        chk = catalog.check_app(row["app"])
        p1 = await extract_pass1_with_llm(
            app_row=row,
            good_urls=good_urls,
            failures=failures,
            composio_check=chk,
            cache=cache,
            llm=llm,
        )
        if "requested" in row["hint"].lower():
            p1.demand_signal = f"Customer-requested in ASSIGNMENT.md ({row['hint']})"
        pass1_records[aid] = p1
        checkpoints.mark(aid, "pass1")

        # Save incremental pass1 snapshot
        ordered_p1 = [pass1_records[k].model_dump() for k in sorted(pass1_records)]
        pass1_file.write_text(json.dumps(ordered_p1, indent=2, ensure_ascii=False), encoding="utf-8")

    # Stage 3 & 5: Probes + Adversarial Verification -> Pass 2
    pass2_records: dict[int, AppRecord] = {}
    for row in target_apps:
        aid = row["id"]
        app_path = apps_dir / f"{aid}.json"
        if resume and checkpoints.is_done(aid, "pass2") and app_path.exists():
            pass2_records[aid] = AppRecord.model_validate_json(app_path.read_text(encoding="utf-8"))
            continue

        p1 = pass1_records[aid]
        candidates = build_candidate_urls(row["app"], row["hint"])
        api_base = get_api_base_candidate(row["app"], row["hint"])
        probe = await probe_app(
            app_id=aid,
            app_name=row["app"],
            candidate_origins=[e.url for e in p1.evidence] + candidates[:2],
            api_base_url=api_base,
            cache=cache,
            probes_dir=probes_dir,
            offline=False,
        )
        # Fetch any additional pricing/auth candidate URLs for adversarial check
        extra_urls: list[str] = []
        for u in candidates[3:]:
            rec = await fetcher.fetch(u)
            if fetcher.to_fetch_failure(rec) is None and len((rec.get("text") or "").strip()) >= 80:
                extra_urls.append(u)

        p2 = await verify_pass2_with_llm(
            pass1_record=p1,
            probe=probe,
            extra_urls=extra_urls,
            cache=cache,
            llm=llm,
        )
        p2 = score_record(p2)
        pass2_records[aid] = p2
        app_path.write_text(p2.model_dump_json(indent=2), encoding="utf-8")
        checkpoints.mark(aid, "pass2")

    return _finalize_outputs(
        root=root,
        all_apps=all_apps,
        records_map=pass2_records,
        cache=cache,
        catalog=catalog,
        elapsed_s=time.monotonic() - t0,
        llm_stats=llm.stats,
    )


async def _rebuild_from_cache(
    *,
    root: Path,
    all_apps: list[dict],
    target_apps: list[dict],
    cache: DiskCache,
    catalog: ComposioCatalogClient,
    t0: float,
) -> dict[str, Any]:
    """Deterministically rebuild scores, validation, build queue, and outputs from /cache + /data/probes."""
    data_dir = root / "data"
    apps_dir = data_dir / "apps"
    probes_dir = data_dir / "probes"
    rebuilt: dict[int, AppRecord] = {}

    for row in target_apps:
        aid = row["id"]
        app_path = apps_dir / f"{aid}.json"
        if not app_path.exists():
            raise FileNotFoundError(
                f"Offline rebuild missing cached app record {app_path}. Run live pipeline first."
            )
        rec = AppRecord.model_validate_json(app_path.read_text(encoding="utf-8"))

        # Re-verify every cited evidence URL & <=25-word snippet against /cache
        verified_ev = []
        for ev in rec.evidence:
            cached_page = cache.verify_snippet_in_cache(ev.url, ev.quoted_snippet)
            if cached_page is not None:
                verified_ev.append(ev)
        rec.evidence = verified_ev
        if not rec.evidence:
            rec.needs_human = True
            rec.buildability = "unknown"

        # Re-apply cached probe facts from /data/probes/<id>.json
        probe_path = probes_dir / f"{aid}.json"
        if probe_path.exists():
            probe = json.loads(probe_path.read_text(encoding="utf-8"))
            rec, _ = apply_probe_facts(rec, probe)

        # Refresh Composio catalog check from cached sitemap/API
        rec.composio_toolkit_exists = catalog.check_app(row["app"])
        rec = enforce_source_hierarchy(rec)
        rec = score_record(rec)
        app_path.write_text(rec.model_dump_json(indent=2), encoding="utf-8")
        rebuilt[aid] = rec

    return _finalize_outputs(
        root=root,
        all_apps=all_apps,
        records_map=rebuilt,
        cache=cache,
        catalog=catalog,
        elapsed_s=time.monotonic() - t0,
        llm_stats=None,
    )


def _finalize_outputs(
    *,
    root: Path,
    all_apps: list[dict],
    records_map: dict[int, AppRecord],
    cache: DiskCache,
    catalog: ComposioCatalogClient,
    elapsed_s: float,
    llm_stats: Any,
) -> dict[str, Any]:
    data_dir = root / "data"
    apps_dir = data_dir / "apps"

    # Load all existing app records if single-app run
    all_records: list[AppRecord] = []
    for row in all_apps:
        aid = row["id"]
        if aid in records_map:
            all_records.append(records_map[aid])
        else:
            p = apps_dir / f"{aid}.json"
            if p.exists():
                all_records.append(AppRecord.model_validate_json(p.read_text(encoding="utf-8")))

    all_records.sort(key=lambda r: r.id)

    # Ensure verification_status reflects blind 25-app sample unless already human_reviewed
    sample_file = data_dir / "sample_25.json"
    if len(all_records) == 100 and not sample_file.exists():
        sample_ids = set(write_ground_truth_artifacts(all_records, data_dir))
    elif sample_file.exists():
        sample_ids = set(json.loads(sample_file.read_text(encoding="utf-8")).get("app_ids", []))
    else:
        sample_ids = set()

    for idx, rec in enumerate(all_records):
        if rec.verification_status != "human_reviewed":
            new_status = "pending_human_review" if rec.id in sample_ids else "not_independently_verified"
            if rec.verification_status != new_status:
                rec = rec.model_copy(update={"verification_status": new_status})
                all_records[idx] = rec
                (apps_dir / f"{rec.id}.json").write_text(rec.model_dump_json(indent=2), encoding="utf-8")

    # Freeze results_pass2.json when full set exists
    if len(all_records) == 100:
        (data_dir / "results_pass2.json").write_text(
            json.dumps([r.model_dump() for r in all_records], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    queue_info = build_queue(all_records, top_n=15)
    scaffolds = generate_top3_scaffolds(queue_info["top_queue"], cache)

    results_payload = {
        "generated_at": utc_now_iso(),
        "elapsed_seconds": round(elapsed_s, 2),
        "composio_catalog_source": catalog.fallback_reason or "Composio REST API v3.1",
        "summary": {
            "total_apps": len(all_records),
            "already_covered_count": queue_info["already_covered_count"],
            "uncovered_count": queue_info["uncovered_count"],
            "needs_human_count": sum(1 for r in all_records if r.needs_human),
        },
        "build_queue_note": queue_info["note"],
        "top_15_build_queue": [r.model_dump() for r in queue_info["top_queue"]],
        "top_3_scaffolds": scaffolds,
        "already_covered": [r.model_dump() for r in queue_info["already_covered"]],
        "apps": [r.model_dump() for r in all_records],
    }
    (data_dir / "results.json").write_text(
        json.dumps(results_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    from eval import compute_eval_report
    from src.html_report import generate_html_report, generate_llms_txt

    eval_report = compute_eval_report(data_dir)
    (data_dir / "eval_report.json").write_text(
        json.dumps(eval_report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    generate_llms_txt(root, results_payload, eval_report)
    generate_html_report(root, results_payload, eval_report)
    return results_payload
