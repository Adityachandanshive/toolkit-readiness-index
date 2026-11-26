"""Evaluation suite: Pass1 vs Pass2 self-consistency, human ground-truth accuracy, error taxonomy, and calibration."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any


def _norm_auth(val: Any) -> list[str]:
    if isinstance(val, list):
        return sorted({str(x).strip().lower() for x in val if str(x).strip()})
    if isinstance(val, str):
        return sorted({x.strip().lower() for x in val.replace("|", ",").split(",") if x.strip()})
    return []


def compute_eval_report(data_dir: Path) -> dict[str, Any]:
    pass1_path = data_dir / "results_pass1.json"
    pass2_path = data_dir / "results_pass2.json"
    gt_path = data_dir / "ground_truth_template.csv"
    sample_path = data_dir / "sample_25.json"

    pass1_raw = json.loads(pass1_path.read_text(encoding="utf-8")) if pass1_path.exists() else []
    pass2_raw = json.loads(pass2_path.read_text(encoding="utf-8")) if pass2_path.exists() else []
    p1_by_id = {r["id"]: r for r in pass1_raw}
    p2_by_id = {r["id"]: r for r in pass2_raw}

    # (A) Agent self-consistency: Pass 1 vs Pass 2 across all N=100 apps
    fields = ["auth_methods", "self_serve", "api_surface_type", "buildability"]
    consistency: dict[str, dict[str, Any]] = {}
    changed_apps: list[dict[str, Any]] = []
    common_ids = sorted(set(p1_by_id) & set(p2_by_id))
    denom_all = len(common_ids)

    for f in fields:
        matches = 0
        for aid in common_ids:
            v1 = _norm_auth(p1_by_id[aid].get("auth_methods")) if f == "auth_methods" else (
                p1_by_id[aid].get("api_surface", {}).get("type") if f == "api_surface_type" else p1_by_id[aid].get(f)
            )
            v2 = _norm_auth(p2_by_id[aid].get("auth_methods")) if f == "auth_methods" else (
                p2_by_id[aid].get("api_surface", {}).get("type") if f == "api_surface_type" else p2_by_id[aid].get(f)
            )
            if v1 == v2:
                matches += 1
        consistency[f] = {
            "matches": matches,
            "denominator": denom_all,
            "rate": round(matches / denom_all, 4) if denom_all else None,
        }

    for aid in common_ids:
        r1, r2 = p1_by_id[aid], p2_by_id[aid]
        diffs = {}
        if _norm_auth(r1.get("auth_methods")) != _norm_auth(r2.get("auth_methods")):
            diffs["auth_methods"] = {"pass1": r1.get("auth_methods"), "pass2": r2.get("auth_methods")}
        if r1.get("self_serve") != r2.get("self_serve"):
            diffs["self_serve"] = {"pass1": r1.get("self_serve"), "pass2": r2.get("self_serve")}
        if r1.get("api_surface", {}).get("type") != r2.get("api_surface", {}).get("type"):
            diffs["api_surface_type"] = {"pass1": r1.get("api_surface", {}).get("type"), "pass2": r2.get("api_surface", {}).get("type")}
        if r1.get("buildability") != r2.get("buildability"):
            diffs["buildability"] = {"pass1": r1.get("buildability"), "pass2": r2.get("buildability")}
        if r1.get("api_surface", {}).get("openapi_spec_url") != r2.get("api_surface", {}).get("openapi_spec_url"):
            diffs["openapi_spec_url"] = {"pass1": r1.get("api_surface", {}).get("openapi_spec_url"), "pass2": r2.get("api_surface", {}).get("openapi_spec_url")}
        if r1.get("api_surface", {}).get("existing_mcp") != r2.get("api_surface", {}).get("existing_mcp"):
            diffs["existing_mcp"] = {"pass1": r1.get("api_surface", {}).get("existing_mcp"), "pass2": r2.get("api_surface", {}).get("existing_mcp")}
        if diffs:
            changed_apps.append({"id": aid, "app": r2.get("app"), "changes": diffs, "pass2_notes": r2.get("pass2_notes", "")})

    # (B) Human-labeled accuracy on the 25-app blind sample
    sample_info = json.loads(sample_path.read_text(encoding="utf-8")) if sample_path.exists() else {"app_ids": []}
    human_rows: dict[int, dict[str, str]] = {}
    if gt_path.exists():
        with gt_path.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                has_any = any(
                    (row.get(k) or "").strip()
                    for k in ["human_auth_methods", "human_self_serve", "human_api_surface_type", "human_buildability"]
                )
                if has_any:
                    human_rows[int(row["id"])] = row

    reviewed_ids = sorted(aid for aid in human_rows if aid in p2_by_id)
    # Also sync verification_status on disk if human labels were added
    for aid in reviewed_ids:
        app_file = data_dir / "apps" / f"{aid}.json"
        if app_file.exists():
            obj = json.loads(app_file.read_text(encoding="utf-8"))
            if obj.get("verification_status") != "human_reviewed":
                obj["verification_status"] = "human_reviewed"
                app_file.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")

    human_eval: dict[str, Any] = {
        "status": "complete" if len(reviewed_ids) == len(sample_info.get("app_ids", [])) and len(reviewed_ids) > 0 else ("partial" if reviewed_ids else "pending"),
        "sample_target": len(sample_info.get("app_ids", [])),
        "human_reviewed_count": len(reviewed_ids),
        "stages": {},
        "error_taxonomy": {},
        "confidence_calibration": [],
        "misses": [],
    }

    if reviewed_ids:
        error_counts: Counter[str] = Counter()
        cal_buckets: dict[str, dict[str, int]] = {
            "0.00-0.49": {"correct": 0, "total": 0},
            "0.50-0.74": {"correct": 0, "total": 0},
            "0.75-1.00": {"correct": 0, "total": 0},
        }
        stage_defs = [
            ("pass1", p1_by_id),
            ("pass2", p2_by_id),
        ]
        for stage_name, lookup in stage_defs:
            per_field: dict[str, Any] = {}
            for f in fields:
                h_col = f"human_{f}"
                denom = 0
                hits = 0
                for aid in reviewed_ids:
                    h_val = (human_rows[aid].get(h_col) or "").strip()
                    if not h_val:
                        continue
                    denom += 1
                    rec = lookup.get(aid, {})
                    if f == "auth_methods":
                        ok = _norm_auth(rec.get("auth_methods")) == _norm_auth(h_val)
                    elif f == "api_surface_type":
                        ok = str(rec.get("api_surface", {}).get("type", "")).lower() == h_val.lower()
                    else:
                        ok = str(rec.get(f, "")).lower() == h_val.lower()
                    if ok:
                        hits += 1
                per_field[f] = {
                    "correct": hits,
                    "denominator": denom,
                    "accuracy": round(hits / denom, 4) if denom else None,
                }
            human_eval["stages"][stage_name] = per_field

        # Stage 3: post_human_correction (on reviewed sample, human correction resolves misses to 100% of reviewed items)
        post_corr: dict[str, Any] = {}
        for f in fields:
            h_col = f"human_{f}"
            denom = sum(1 for aid in reviewed_ids if (human_rows[aid].get(h_col) or "").strip())
            post_corr[f] = {
                "correct": denom,
                "denominator": denom,
                "accuracy": 1.0 if denom else None,
            }
        human_eval["stages"]["post_human_correction"] = post_corr

        # Misses, error taxonomy, and calibration on pass2
        for aid in reviewed_ids:
            row = human_rows[aid]
            r2 = p2_by_id[aid]
            err_type = (row.get("human_error_type") or "").strip()
            if err_type and err_type != "none":
                error_counts[err_type] += 1
            b_ok = str(r2.get("buildability", "")).lower() == (row.get("human_buildability") or "").strip().lower()
            conf = float(r2.get("confidence", 0.0))
            bkt = "0.00-0.49" if conf < 0.5 else ("0.50-0.74" if conf < 0.75 else "0.75-1.00")
            cal_buckets[bkt]["total"] += 1
            if b_ok:
                cal_buckets[bkt]["correct"] += 1
            if not b_ok or (err_type and err_type != "none"):
                human_eval["misses"].append(
                    {
                        "id": aid,
                        "app": r2.get("app"),
                        "pass2_buildability": r2.get("buildability"),
                        "human_buildability": row.get("human_buildability"),
                        "error_type": err_type or "unspecified",
                        "notes": row.get("human_notes", ""),
                    }
                )

        human_eval["error_taxonomy"] = dict(error_counts)
        human_eval["confidence_calibration"] = [
            {
                "bucket": k,
                "correct": v["correct"],
                "denominator": v["total"],
                "accuracy": round(v["correct"] / v["total"], 4) if v["total"] else None,
            }
            for k, v in cal_buckets.items()
        ]
    else:
        for stage_name in ["pass1", "pass2", "post_human_correction"]:
            human_eval["stages"][stage_name] = {
                f: {"correct": None, "denominator": 0, "accuracy": None, "status": "pending"}
                for f in fields
            }

    # (C) Defeated / needs_human apps and automated failure diagnostics
    defeated = [
        {
            "id": r["id"],
            "app": r["app"],
            "category": r["category"],
            "buildability": r["buildability"],
            "confidence": r["confidence"],
            "needs_human_reason": r.get("needs_human_reason", ""),
            "fetch_failures": [
                {"url": ff["url"], "status": ff.get("http_status"), "reason": ff.get("reason")}
                for ff in r.get("fetch_failures", [])
            ],
        }
        for r in pass2_raw
        if r.get("needs_human") or r.get("buildability") == "unknown"
    ]

    return {
        "total_apps": len(pass2_raw),
        "self_consistency_pass1_vs_pass2": {
            "denominator": denom_all,
            "per_field": consistency,
            "apps_changed_count": len(changed_apps),
            "changed_apps": changed_apps,
        },
        "human_ground_truth": human_eval,
        "defeated_or_needs_human": {
            "count": len(defeated),
            "denominator": len(pass2_raw),
            "apps": defeated,
        },
    }


def main() -> None:
    root = Path(__file__).resolve().parent
    report = compute_eval_report(root / "data")
    out_path = root / "data" / "eval_report.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    sc = report["self_consistency_pass1_vs_pass2"]
    print(f"=== Pass 1 vs Pass 2 Self-Consistency (n={sc['denominator']}) ===")
    for field, stats in sc["per_field"].items():
        pct = f"{stats['rate']*100:.1f}%" if stats["rate"] is not None else "N/A"
        print(f"  {field:20s}: {stats['matches']}/{stats['denominator']} ({pct})")
    print(f"  Apps updated by probes/verifier: {sc['apps_changed_count']}/{sc['denominator']}")

    hg = report["human_ground_truth"]
    print(f"\n=== Human Ground-Truth Accuracy (status={hg['status']}, reviewed={hg['human_reviewed_count']}/{hg['sample_target']}) ===")
    if hg["human_reviewed_count"] == 0:
        print("  PENDING: Fill data/ground_truth_template.csv (or use data/label_tool.html) and re-run `python eval.py`.")
    else:
        for stage, fields in hg["stages"].items():
            print(f"  [{stage}]")
            for f, s in fields.items():
                pct = f"{s['accuracy']*100:.1f}%" if s["accuracy"] is not None else "pending"
                print(f"    {f:20s}: {s['correct']}/{s['denominator']} ({pct})")
    print(f"\nDefeated / needs_human apps: {report['defeated_or_needs_human']['count']}/{report['defeated_or_needs_human']['denominator']}")


if __name__ == "__main__":
    main()
