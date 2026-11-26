"""Stage 2 Extractor: grounded extraction from cached official docs + strict evidence verifier."""

from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from src.cache import DiskCache
from src.llm import AsyncLLMClient
from src.schema import (
    ApiBreadth,
    ApiSurface,
    ApiSurfaceType,
    AppRecord,
    AuthMethod,
    BuildabilityVerdict,
    ComposioCatalogCheck,
    EvidenceItem,
    FetchFailure,
    SelfServeStatus,
    SourceType,
    TriState,
    count_words,
)


class LLMExtractionOutput(BaseModel):
    """Structured JSON returned by Stage 2 extraction LLM."""

    one_line: str = Field(..., min_length=5)
    auth_methods: list[AuthMethod] = Field(default_factory=list)
    self_serve: SelfServeStatus = "unknown"
    api_type: ApiSurfaceType = "unknown"
    api_breadth: ApiBreadth = "unknown"
    openapi_spec_url: Optional[str] = None
    existing_mcp: Optional[str] = None
    api_notes: str = ""
    buildability: BuildabilityVerdict = "unknown"
    main_blocker: str = "none"
    webhooks_supported: TriState = "unknown"
    sandbox_available: TriState = "unknown"
    rate_limit_notes: str = "unknown"
    confidence: float = Field(0.3, ge=0.0, le=1.0)
    needs_human: bool = False
    needs_human_reason: str = ""
    evidence: list[dict[str, str]] = Field(default_factory=list)


EXTRACTION_SYSTEM_PROMPT = """You are an AI Product Operations researcher evaluating whether a SaaS/AI app can become a Composio agent toolkit.
STRICT RULES:
1. Extract claims ONLY from the provided fetched page text. Do NOT use outside memory.
2. Every claim must be backed by an exact verbatim quoted_snippet (<= 25 words) copied directly from one of the provided URLs with HTTP 200.
3. If a page failed to fetch or does not mention a field, set that field to "unknown" (never guess negative claims like "no API" just because docs were not fetched).
4. If evidence is missing or unclear, set needs_human=true and explain why.
5. Source hierarchy: official_api_docs > official_dev_portal > official_pricing_auth > public_github > third_party.
Return valid JSON matching the requested schema."""


def classify_source_type(url: str, app_hint: str = "") -> SourceType:
    low = url.lower()
    host = urlparse(low).netloc
    if "github.com" in host or "raw.githubusercontent.com" in host:
        return "public_github"
    if any(k in low for k in ["/pricing", "/plans", "/billing", "/subscription"]):
        return "official_pricing_auth"
    if any(k in low for k in ["/api", "/reference", "/rest", "/graphql", "/v1", "/v2", "/v3", "openapi", "swagger", "docs."]):
        return "official_api_docs"
    if any(k in host for k in ["developer.", "developers.", "dev.", "open."]):
        return "official_dev_portal"
    hint_host = re.sub(r"[^a-z0-9.-]", "", app_hint.lower().split()[0]) if app_hint else ""
    if hint_host and (hint_host.split("/")[0] in host or host in hint_host):
        return "official_dev_portal"
    return "third_party"


def _normalize_ws(text: str) -> str:
    return " ".join(text.split())


def verify_and_trim_snippet(cached_text: str, raw_snippet: str) -> Optional[str]:
    """Ensure snippet exists in cached_text and is <= 25 words."""
    clean_snip = _normalize_ws(raw_snippet).strip("\"'` ")
    if not clean_snip:
        return None
    words = clean_snip.split()
    if len(words) > 25:
        clean_snip = " ".join(words[:25])
    norm_cache = _normalize_ws(cached_text).lower()
    if clean_snip.lower() in norm_cache:
        return clean_snip
    # Try matching first 12 words if punctuation/ellipses caused minor mismatch
    if len(words) >= 6:
        prefix = " ".join(words[: min(12, len(words))]).lower()
        idx = norm_cache.find(prefix)
        if idx != -1:
            # Extract exact slice from original whitespace-normalized text
            orig_norm = _normalize_ws(cached_text)
            sub_words = orig_norm[idx : idx + 220].split()[:25]
            return " ".join(sub_words)
    return None


def ground_evidence_items(
    raw_items: list[dict[str, Any]],
    cache: DiskCache,
    app_hint: str = "",
) -> list[EvidenceItem]:
    """Convert raw evidence dicts into strict EvidenceItems verified against /cache."""
    grounded: list[EvidenceItem] = []
    seen: set[tuple[str, str]] = set()
    for item in raw_items:
        url = str(item.get("url") or "").strip()
        snippet = str(item.get("quoted_snippet") or "").strip()
        if not url or not snippet:
            continue
        entry = cache.get(url)
        if not entry or entry.get("http_status") != 200 or entry.get("error"):
            continue
        verified_snip = verify_and_trim_snippet(entry.get("text") or "", snippet)
        if not verified_snip or count_words(verified_snip) > 25:
            continue
        key = (url, verified_snip.lower())
        if key in seen:
            continue
        seen.add(key)
        stype = item.get("source_type")
        if stype not in {
            "official_api_docs",
            "official_dev_portal",
            "official_pricing_auth",
            "public_github",
            "third_party",
        }:
            stype = classify_source_type(url, app_hint)
        grounded.append(
            EvidenceItem(
                url=url,
                source_type=stype,
                http_status=200,
                fetched_at=entry["fetched_at"],
                quoted_snippet=verified_snip,
                content_hash=entry["content_hash"],
            )
        )
    return grounded


def build_prompt_context(urls: list[str], cache: DiskCache, max_chars_per_page: int = 6000) -> str:
    blocks: list[str] = []
    for u in urls:
        rec = cache.get(u)
        if not rec or rec.get("http_status") != 200 or rec.get("error"):
            continue
        txt = (rec.get("text") or "")[:max_chars_per_page]
        blocks.append(f"=== URL: {u} (HTTP 200, fetched_at={rec.get('fetched_at')}) ===\n{txt}")
    return "\n\n".join(blocks)


async def extract_pass1_with_llm(
    *,
    app_row: dict,
    good_urls: list[str],
    failures: list[FetchFailure],
    composio_check: ComposioCatalogCheck,
    cache: DiskCache,
    llm: AsyncLLMClient,
) -> AppRecord:
    """Run Pass 1 extraction using configured AsyncLLMClient (before probes/verifier)."""
    context_text = build_prompt_context(good_urls, cache)
    if not context_text:
        return AppRecord(
            id=app_row["id"],
            app=app_row["app"],
            hint=app_row["hint"],
            category=app_row["category"],
            one_line=f"{app_row['app']} ({app_row['category']}) — official docs could not be fetched.",
            auth_methods=[],
            self_serve="unknown",
            api_surface=ApiSurface(type="unknown", breadth="unknown"),
            buildability="unknown",
            main_blocker="docs_fetch_failed",
            webhooks_supported="unknown",
            sandbox_available="unknown",
            rate_limit_notes="unknown",
            composio_toolkit_exists=composio_check,
            confidence=0.1,
            evidence=[],
            fetch_failures=failures,
            needs_human=True,
            needs_human_reason="All candidate official URLs failed to fetch (non-200 or JS-blocked).",
            verification_status="not_independently_verified",
        )

    user_prompt = (
        f"App #{app_row['id']}: {app_row['app']}\n"
        f"Category: {app_row['category']}\n"
        f"Hint: {app_row['hint']}\n\n"
        f"Fetched official pages (HTTP 200):\n{context_text}\n\n"
        "Return JSON with fields: one_line, auth_methods (list from oauth2/api_key/basic/bearer_token/other), "
        "self_serve (free_self_serve|trial|paid_required|admin_approval|partner_gated|contact_sales|unknown), "
        "api_type (rest|graphql|rest_and_graphql|rpc_or_sdk|cli_only|none|unknown), "
        "api_breadth (broad|moderate|narrow|none|unknown), openapi_spec_url, existing_mcp, api_notes, "
        "buildability (ready_now|ready_with_caveats|needs_outreach|not_feasible|unknown), main_blocker, "
        "webhooks_supported (yes|no|unknown), sandbox_available (yes|no|unknown), rate_limit_notes, "
        "confidence (0-1), needs_human (bool), needs_human_reason, "
        "evidence (list of {url, source_type, quoted_snippet <= 25 words})."
    )
    out, _model = await llm.complete_json(EXTRACTION_SYSTEM_PROMPT, user_prompt, LLMExtractionOutput)
    evidence = ground_evidence_items(out.evidence, cache, app_row["hint"])

    # Enforce strict honesty: no verified evidence -> unknown + needs_human
    conf = out.confidence
    if failures:
        conf = max(0.1, min(conf, 1.0 - 0.12 * min(3, len(failures))))
    needs_human = out.needs_human or (len(evidence) == 0) or (out.buildability == "unknown")
    reason = out.needs_human_reason
    if not evidence:
        buildability: BuildabilityVerdict = "unknown"
        reason = reason or "No verifiable <=25-word snippet matched cached HTTP 200 pages."
        conf = min(conf, 0.25)
    else:
        buildability = out.buildability

    return AppRecord(
        id=app_row["id"],
        app=app_row["app"],
        hint=app_row["hint"],
        category=app_row["category"],
        one_line=out.one_line,
        auth_methods=out.auth_methods,
        self_serve=out.self_serve,
        api_surface=ApiSurface(
            type=out.api_type,
            breadth=out.api_breadth,
            openapi_spec_url=out.openapi_spec_url,
            existing_mcp=out.existing_mcp,
            notes=out.api_notes,
        ),
        buildability=buildability,
        main_blocker=out.main_blocker or "none",
        webhooks_supported=out.webhooks_supported,
        sandbox_available=out.sandbox_available,
        rate_limit_notes=out.rate_limit_notes,
        composio_toolkit_exists=composio_check,
        confidence=round(conf, 2),
        evidence=evidence,
        fetch_failures=failures,
        needs_human=needs_human,
        needs_human_reason=reason,
        verification_status="not_independently_verified",
    )
