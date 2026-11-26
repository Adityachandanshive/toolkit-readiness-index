"""Unit tests for parser, strict Pydantic evidence rules, scoring formula, and Build Queue exclusion."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from src.cache import DiskCache
from src.extractor import ground_evidence_items
from src.parser import parse_assignment_markdown
from src.schema import (
    ApiSurface,
    AppRecord,
    ComposioCatalogCheck,
    EvidenceItem,
    FetchFailure,
)
from src.scoring import build_queue, compute_score, score_record
from src.verifier import enforce_source_hierarchy


def _dummy_catalog(exists: bool = False, slug: str | None = None) -> ComposioCatalogCheck:
    return ComposioCatalogCheck(
        exists=exists,
        slug=slug,
        source="https://docs.composio.dev/sitemap.xml",
        fetched_at="2026-11-26T00:00:00+00:00",
    )


def _valid_evidence(source_type: str = "official_api_docs") -> EvidenceItem:
    return EvidenceItem(
        url="https://docs.example.com/api",
        source_type=source_type,  # type: ignore[arg-type]
        http_status=200,
        fetched_at="2026-11-26T00:00:00+00:00",
        quoted_snippet="Authenticate requests using a Bearer API key in the Authorization header.",
        content_hash="a" * 64,
    )


def test_assignment_parses_100_apps_across_10_categories() -> None:
    root = Path(__file__).resolve().parent.parent
    apps = parse_assignment_markdown(root / "ASSIGNMENT.md")
    assert len(apps) == 100
    assert len({a["category"] for a in apps}) == 10
    assert [a["id"] for a in apps] == list(range(1, 101))


def test_failed_fetch_is_never_valid_evidence() -> None:
    for bad_status in [401, 403, 404, 429, 500]:
        with pytest.raises(ValidationError):
            EvidenceItem(
                url="https://docs.example.com/api",
                source_type="official_api_docs",
                http_status=bad_status,
                fetched_at="2026-11-26T00:00:00+00:00",
                quoted_snippet="Access denied or page not found.",
                content_hash="b" * 64,
            )


def test_snippet_exceeding_25_words_is_rejected() -> None:
    long_quote = " ".join(f"word{i}" for i in range(26))
    with pytest.raises(ValidationError):
        EvidenceItem(
            url="https://docs.example.com/api",
            source_type="official_api_docs",
            http_status=200,
            fetched_at="2026-11-26T00:00:00+00:00",
            quoted_snippet=long_quote,
            content_hash="c" * 64,
        )


def test_missing_evidence_requires_needs_human() -> None:
    with pytest.raises(ValidationError):
        AppRecord(
            id=1,
            app="TestApp",
            category="CRM and Sales",
            one_line="Test app with missing evidence.",
            composio_toolkit_exists=_dummy_catalog(),
            confidence=0.5,
            evidence=[],
            needs_human=False,
        )


def test_unknown_buildability_requires_needs_human() -> None:
    with pytest.raises(ValidationError):
        AppRecord(
            id=1,
            app="TestApp",
            category="CRM and Sales",
            one_line="Test app with unknown buildability.",
            buildability="unknown",
            composio_toolkit_exists=_dummy_catalog(),
            confidence=0.4,
            evidence=[_valid_evidence()],
            needs_human=False,
        )


def test_scoring_formula_bounds_and_perfect_100() -> None:
    perfect = AppRecord(
        id=95,
        app="Reducto",
        category="AI, Research and Media-native",
        one_line="Document parsing API.",
        auth_methods=["api_key"],
        self_serve="free_self_serve",
        api_surface=ApiSurface(
            type="rest",
            breadth="broad",
            openapi_spec_url="https://docs.reducto.ai/openapi.json",
            existing_mcp="official:https://docs.reducto.ai/mcp",
        ),
        buildability="ready_now",
        composio_toolkit_exists=_dummy_catalog(exists=False),
        confidence=0.95,
        evidence=[_valid_evidence()],
    )
    b = compute_score(perfect)
    assert b.auth_accessibility == 20
    assert b.self_serve_availability == 20
    assert b.api_breadth == 20
    assert b.openapi_spec_availability == 15
    assert b.existing_mcp == 10
    assert b.absence_of_blockers == 15
    assert b.total == 100

    unknown_app = AppRecord(
        id=90,
        app="PitchBook",
        category="Finance and Fintech",
        one_line="Financial data platform with blocked docs.",
        auth_methods=[],
        self_serve="unknown",
        api_surface=ApiSurface(type="unknown", breadth="unknown"),
        buildability="unknown",
        composio_toolkit_exists=_dummy_catalog(exists=False),
        confidence=0.1,
        evidence=[],
        fetch_failures=[FetchFailure(url="https://pitchbook.com", http_status=403, reason="http_403", fetched_at="2026-11-26T00:00:00Z")],
        needs_human=True,
        needs_human_reason="403 Forbidden",
    )
    assert compute_score(unknown_app).total == 0


def test_composio_toolkit_exists_is_exclusion_not_positive_signal() -> None:
    uncovered = score_record(
        AppRecord(
            id=52,
            app="SE Ranking",
            category="Data, SEO and Scraping",
            one_line="SEO platform API.",
            auth_methods=["api_key"],
            self_serve="trial",
            api_surface=ApiSurface(type="rest", breadth="broad"),
            buildability="ready_now",
            composio_toolkit_exists=_dummy_catalog(exists=False),
            confidence=0.9,
            evidence=[_valid_evidence()],
        )
    )
    covered = score_record(
        uncovered.model_copy(
            update={
                "id": 81,
                "app": "Stripe",
                "composio_toolkit_exists": _dummy_catalog(exists=True, slug="stripe"),
            }
        )
    )
    # Identical technical score; Composio existence does NOT inflate score
    assert covered.readiness_score == uncovered.readiness_score
    q = build_queue([covered, uncovered], top_n=15)
    assert [r.app for r in q["top_queue"]] == ["SE Ranking"]
    assert [r.app for r in q["already_covered"]] == ["Stripe"]


def test_cache_and_ground_evidence_rejects_unverified_urls(tmp_path: Path) -> None:
    cache = DiskCache(tmp_path / "cache")
    cache.put(
        "https://docs.ok.test/auth",
        final_url="https://docs.ok.test/auth",
        http_status=200,
        headers={"content-type": "text/plain"},
        text="Use your API key in the X-API-Key header for all endpoints.",
    )
    cache.put(
        "https://docs.bad.test/403",
        final_url="https://docs.bad.test/403",
        http_status=403,
        headers={},
        text="Forbidden",
        error="http_403",
    )
    items = ground_evidence_items(
        [
            {"url": "https://docs.ok.test/auth", "quoted_snippet": "Use your API key in the X-API-Key header"},
            {"url": "https://docs.bad.test/403", "quoted_snippet": "Forbidden"},
            {"url": "https://docs.ok.test/auth", "quoted_snippet": "Fabricated quote not in page"},
            {"url": "https://never-fetched.test/docs", "quoted_snippet": "Never fetched"},
        ],
        cache,
    )
    assert len(items) == 1
    assert items[0].url == "https://docs.ok.test/auth"


def test_source_hierarchy_prioritizes_official_docs() -> None:
    rec = AppRecord(
        id=10,
        app="Example",
        category="CRM and Sales",
        one_line="Example CRM.",
        buildability="ready_now",
        composio_toolkit_exists=_dummy_catalog(),
        confidence=0.9,
        evidence=[
            _valid_evidence("third_party"),
            _valid_evidence("official_api_docs"),
        ],
    )
    sorted_rec = enforce_source_hierarchy(rec)
    assert sorted_rec.evidence[0].source_type == "official_api_docs"


def test_scaffold_parses_full_and_truncated_openapi() -> None:
    from src.scaffold import scaffold_from_openapi

    rec = AppRecord(
        id=95,
        app="Reducto",
        category="AI, Research and Media-native",
        one_line="Document parsing API.",
        buildability="ready_now",
        composio_toolkit_exists=_dummy_catalog(),
        confidence=0.95,
        evidence=[_valid_evidence()],
    )
    truncated = '{"openapi":"3.1.0","paths":{"/parse":{"post":{"summary":"Parse doc","operationId":"parse_doc","requestBody":{"required":true,"content":{"application/json":{}}}}},"/split":{"post":{"summary":"Split"'
    tools = scaffold_from_openapi(rec, truncated)
    assert len(tools) == 1
    assert tools[0]["tool_name"] == "REDUCTO_PARSE_DOC"
    assert tools[0]["method"] == "POST"
    assert tools[0]["path"] == "/parse"


def test_all_100_records_and_offline_outputs_exist() -> None:
    root = Path(__file__).resolve().parent.parent
    apps_dir = root / "data" / "apps"
    files = sorted(apps_dir.glob("*.json"))
    assert len(files) == 100
    for f in files:
        rec = AppRecord.model_validate_json(f.read_text(encoding="utf-8"))
        assert rec.verification_status in {
            "human_reviewed",
            "pending_human_review",
            "not_independently_verified",
        }
    assert (root / "data" / "results_pass1.json").exists()
    assert (root / "data" / "results_pass2.json").exists()
    assert (root / "data" / "results.json").exists()
    assert (root / "docs" / "index.html").exists()
    assert (root / "llms.txt").exists()

