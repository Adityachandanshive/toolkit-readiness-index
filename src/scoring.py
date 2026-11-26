"""Deterministic Readiness Score (0-100) and Build Queue ranking."""

from __future__ import annotations

from typing import Any

from src.schema import AppRecord, ScoreBreakdown


def compute_score(record: AppRecord) -> ScoreBreakdown:
    """Compute deterministic 0-100 Readiness Score per the exact rubric."""
    # 1. Auth accessibility (0-20)
    auths = set(record.auth_methods)
    if auths & {"api_key", "bearer_token", "basic"}:
        auth_score = 20
    elif "oauth2" in auths:
        auth_score = 15
    elif "other" in auths:
        auth_score = 8
    else:
        auth_score = 0

    # 2. Self-serve availability (0-20)
    self_serve_map = {
        "free_self_serve": 20,
        "trial": 15,
        "paid_required": 10,
        "admin_approval": 6,
        "partner_gated": 2,
        "contact_sales": 2,
        "unknown": 0,
    }
    self_serve_score = self_serve_map[record.self_serve]

    # 3. API breadth (0-20)
    if record.api_surface.type in {"none", "unknown"}:
        breadth_score = 0
    elif record.api_surface.type == "cli_only":
        breadth_score = 4
    else:
        breadth_map = {"broad": 20, "moderate": 14, "narrow": 8, "none": 0, "unknown": 0}
        breadth_score = breadth_map[record.api_surface.breadth]

    # 4. OpenAPI / spec availability (0-15)
    if record.api_surface.openapi_spec_url:
        spec_score = 15
    elif record.api_surface.type in {"graphql", "rest_and_graphql"}:
        spec_score = 10  # GraphQL introspection provides machine-readable schema
    else:
        spec_score = 0

    # 5. Existing MCP (0-10)
    mcp_val = (record.api_surface.existing_mcp or "").strip()
    if mcp_val.lower().startswith("official:"):
        mcp_score = 10
    elif mcp_val:
        mcp_score = 7
    else:
        mcp_score = 0

    # 6. Absence of blockers (0-15)
    blocker_map = {
        "ready_now": 15,
        "ready_with_caveats": 10,
        "needs_outreach": 3,
        "not_feasible": 0,
        "unknown": 0,
    }
    blocker_score = blocker_map[record.buildability]
    if record.conflicts or record.needs_human:
        blocker_score = max(0, blocker_score - 3)

    total = (
        auth_score
        + self_serve_score
        + breadth_score
        + spec_score
        + mcp_score
        + blocker_score
    )
    return ScoreBreakdown(
        auth_accessibility=auth_score,
        self_serve_availability=self_serve_score,
        api_breadth=breadth_score,
        openapi_spec_availability=spec_score,
        existing_mcp=mcp_score,
        absence_of_blockers=blocker_score,
        total=total,
    )


def score_record(record: AppRecord) -> AppRecord:
    """Return a copy of record with updated score_breakdown and readiness_score."""
    breakdown = compute_score(record)
    return record.model_copy(
        update={"score_breakdown": breakdown, "readiness_score": breakdown.total}
    )


def build_queue(records: list[AppRecord], top_n: int = 15) -> dict[str, Any]:
    """Rank top N non-excluded apps by Readiness Score; separate already-covered Composio apps."""
    already_covered = [r for r in records if r.composio_toolkit_exists.exists]
    candidates = [r for r in records if not r.composio_toolkit_exists.exists]

    # Deterministic tie-breaking: higher score, higher confidence, fewer blockers, lower id
    buildability_rank = {
        "ready_now": 4,
        "ready_with_caveats": 3,
        "needs_outreach": 2,
        "unknown": 1,
        "not_feasible": 0,
    }
    candidates.sort(
        key=lambda r: (
            -r.readiness_score,
            -buildability_rank[r.buildability],
            -r.confidence,
            r.id,
        )
    )
    already_covered.sort(key=lambda r: (-r.readiness_score, r.id))

    return {
        "note": (
            "Build Queue ranks non-excluded apps by technical Readiness Score + access ease, "
            "NOT market demand. Demand signal is shown only where explicitly sourced."
        ),
        "total_apps": len(records),
        "already_covered_count": len(already_covered),
        "uncovered_count": len(candidates),
        "top_queue": candidates[:top_n],
        "remaining_uncovered": candidates[top_n:],
        "already_covered": already_covered,
    }
