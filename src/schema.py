"""Strict Pydantic schema for Toolkit Readiness Index records and evidence rules."""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

AuthMethod = Literal["oauth2", "api_key", "basic", "bearer_token", "other"]
SelfServeStatus = Literal[
    "free_self_serve",
    "trial",
    "paid_required",
    "admin_approval",
    "partner_gated",
    "contact_sales",
    "unknown",
]
ApiSurfaceType = Literal[
    "rest",
    "graphql",
    "rest_and_graphql",
    "rpc_or_sdk",
    "cli_only",
    "none",
    "unknown",
]
ApiBreadth = Literal["broad", "moderate", "narrow", "none", "unknown"]
BuildabilityVerdict = Literal[
    "ready_now",
    "ready_with_caveats",
    "needs_outreach",
    "not_feasible",
    "unknown",
]
SourceType = Literal[
    "official_api_docs",
    "official_dev_portal",
    "official_pricing_auth",
    "public_github",
    "third_party",
]
VerificationStatus = Literal[
    "human_reviewed",
    "pending_human_review",
    "not_independently_verified",
]
TriState = Literal["yes", "no", "unknown"]

SOURCE_PRIORITY: dict[SourceType, int] = {
    "official_api_docs": 5,
    "official_dev_portal": 4,
    "official_pricing_auth": 3,
    "public_github": 2,
    "third_party": 1,
}


def count_words(text: str) -> int:
    return len(re.findall(r"\S+", text.strip()))


class EvidenceItem(BaseModel):
    """Single verifiable piece of evidence from a successfully fetched URL."""

    url: str = Field(..., min_length=8)
    source_type: SourceType
    http_status: int
    fetched_at: str = Field(..., min_length=10)
    quoted_snippet: str = Field(..., min_length=3)
    content_hash: str = Field(..., min_length=16)

    @field_validator("http_status")
    @classmethod
    def must_be_http_200(cls, v: int) -> int:
        if v != 200:
            raise ValueError(
                f"Failed fetch (HTTP {v}) is NEVER valid evidence; record it in fetch_failures instead."
            )
        return v

    @field_validator("quoted_snippet")
    @classmethod
    def snippet_max_25_words(cls, v: str) -> str:
        words = count_words(v)
        if words == 0:
            raise ValueError("quoted_snippet cannot be empty")
        if words > 25:
            raise ValueError(f"quoted_snippet exceeds 25-word limit ({words} words)")
        return " ".join(v.strip().split())

    @field_validator("url")
    @classmethod
    def must_be_http_url(cls, v: str) -> str:
        if not (v.startswith("https://") or v.startswith("http://")):
            raise ValueError("Evidence url must start with http:// or https://")
        return v


class FetchFailure(BaseModel):
    """Recorded failed fetch (non-200, timeout, JS-blocked, paywalled)."""

    url: str
    http_status: Optional[int] = None
    reason: str
    fetched_at: str


class ApiSurface(BaseModel):
    """API surface description for an app."""

    type: ApiSurfaceType = "unknown"
    breadth: ApiBreadth = "unknown"
    openapi_spec_url: Optional[str] = None
    existing_mcp: Optional[str] = None
    notes: str = ""


class ComposioCatalogCheck(BaseModel):
    """Whether Composio already ships a toolkit for this app (exclusion flag)."""

    exists: bool = False
    slug: Optional[str] = None
    source: str
    fetched_at: str


class ScoreBreakdown(BaseModel):
    """Deterministic 0-100 Readiness Score breakdown."""

    auth_accessibility: int = Field(0, ge=0, le=20)
    self_serve_availability: int = Field(0, ge=0, le=20)
    api_breadth: int = Field(0, ge=0, le=20)
    openapi_spec_availability: int = Field(0, ge=0, le=15)
    existing_mcp: int = Field(0, ge=0, le=10)
    absence_of_blockers: int = Field(0, ge=0, le=15)
    total: int = Field(0, ge=0, le=100)

    @model_validator(mode="after")
    def total_matches_sum(self) -> "ScoreBreakdown":
        expected = (
            self.auth_accessibility
            + self.self_serve_availability
            + self.api_breadth
            + self.openapi_spec_availability
            + self.existing_mcp
            + self.absence_of_blockers
        )
        if self.total != expected:
            raise ValueError(f"Score total {self.total} != sum {expected}")
        return self


class AppRecord(BaseModel):
    """Validated per-app schema stored in /data/apps/<id>.json."""

    id: int = Field(..., ge=1, le=100)
    app: str = Field(..., min_length=1)
    hint: str = ""
    category: str = Field(..., min_length=1)
    one_line: str = Field(..., min_length=5)
    auth_methods: list[AuthMethod] = Field(default_factory=list)
    self_serve: SelfServeStatus = "unknown"
    api_surface: ApiSurface = Field(default_factory=ApiSurface)
    buildability: BuildabilityVerdict = "unknown"
    main_blocker: str = "none"
    webhooks_supported: TriState = "unknown"
    sandbox_available: TriState = "unknown"
    rate_limit_notes: str = "unknown"
    composio_toolkit_exists: ComposioCatalogCheck
    confidence: float = Field(..., ge=0.0, le=1.0)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    fetch_failures: list[FetchFailure] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    needs_human: bool = False
    needs_human_reason: str = ""
    verification_status: VerificationStatus = "not_independently_verified"
    demand_signal: Optional[str] = None
    readiness_score: int = Field(0, ge=0, le=100)
    score_breakdown: Optional[ScoreBreakdown] = None
    pass1_verdict: Optional[dict] = None
    pass2_notes: Optional[str] = None

    @model_validator(mode="after")
    def enforce_evidence_honesty(self) -> "AppRecord":
        if not self.evidence and not self.needs_human:
            raise ValueError("App with zero valid evidence must set needs_human=True")
        if self.buildability == "unknown" and not self.needs_human:
            raise ValueError("App with buildability='unknown' must set needs_human=True")
        if self.conflicts and not self.needs_human and self.confidence > 0.75:
            raise ValueError("Conflicting evidence must cap confidence <= 0.75 or flag needs_human")
        return self
