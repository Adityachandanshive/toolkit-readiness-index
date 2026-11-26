"""Stage 5 Adversarial Verifier: independent refutation pass using probes + fresh docs."""

from __future__ import annotations

import json
from typing import Any, Optional

from pydantic import BaseModel, Field

from src.cache import DiskCache
from src.extractor import ground_evidence_items
from src.llm import AsyncLLMClient
from src.schema import (
    SOURCE_PRIORITY,
    ApiBreadth,
    ApiSurfaceType,
    AppRecord,
    AuthMethod,
    BuildabilityVerdict,
    SelfServeStatus,
    TriState,
)


class AdversarialRefutationOutput(BaseModel):
    agrees_with_pass1: bool
    disagreements: list[str] = Field(default_factory=list)
    corrected_auth_methods: Optional[list[AuthMethod]] = None
    corrected_self_serve: Optional[SelfServeStatus] = None
    corrected_api_type: Optional[ApiSurfaceType] = None
    corrected_api_breadth: Optional[ApiBreadth] = None
    corrected_openapi_spec_url: Optional[str] = None
    corrected_existing_mcp: Optional[str] = None
    corrected_buildability: Optional[BuildabilityVerdict] = None
    corrected_main_blocker: Optional[str] = None
    corrected_webhooks_supported: Optional[TriState] = None
    corrected_sandbox_available: Optional[TriState] = None
    corrected_rate_limit_notes: Optional[str] = None
    additional_evidence: list[dict[str, str]] = Field(default_factory=list)
    third_party_conflicts: list[str] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    needs_human: bool = False
    needs_human_reason: str = ""
    verifier_summary: str = ""


VERIFIER_SYSTEM_PROMPT = """You are an adversarial QA verifier whose job is to REFUTE Pass 1 extraction verdicts.
Compare the Pass 1 verdict against:
1) Live HTTP probe results (/openapi.json, /.well-known/oauth-authorization-server, unauthenticated API status + WWW-Authenticate header, GitHub MCP repos).
2) Additional fetched official docs.
Rules:
- Look specifically for over-optimistic claims (e.g., Pass 1 said free_self_serve when pricing/dev portal says contact_sales or admin_approval, or Pass 1 missed OAuth2/API key shown by WWW-Authenticate, or Pass 1 missed an OpenAPI spec or existing MCP).
- Third-party sources NEVER override official docs; if they disagree, record the conflict in third_party_conflicts and set needs_human=true.
- Every new claim must include a <=25-word verbatim quoted_snippet from an HTTP 200 URL.
Return valid JSON."""


def apply_probe_facts(record: AppRecord, probe: dict[str, Any]) -> tuple[AppRecord, list[str]]:
    """Deterministically cross-check Pass 1 against hard HTTP probe facts."""
    notes: list[str] = []
    updated = record.model_copy(deep=True)

    # 1. Verified OpenAPI spec discovered by probe
    for op in probe.get("openapi_probes") or []:
        if op.get("is_openapi_spec") and op.get("http_status") == 200:
            if not updated.api_surface.openapi_spec_url:
                updated.api_surface.openapi_spec_url = op["url"]
                notes.append(f"Probe discovered OpenAPI spec at {op['url']}")
            break

    # 2. .well-known OAuth / OIDC metadata check
    for wk in probe.get("wellknown_probes") or []:
        if wk.get("is_oauth_metadata") and wk.get("http_status") == 200:
            if "oauth2" not in updated.auth_methods:
                updated.auth_methods.append("oauth2")
                notes.append(f"Probe discovered OAuth/OIDC metadata at {wk['url']}")
            break

    # 3. WWW-Authenticate header check on unauthenticated API call
    unauth = probe.get("unauth_api_probe") or {}
    www_auth = (unauth.get("www_authenticate") or "").lower()
    if "bearer" in www_auth and not ({"bearer_token", "oauth2", "api_key"} & set(updated.auth_methods)):
        updated.auth_methods.append("bearer_token")
        notes.append(f"Probe WWW-Authenticate header indicates Bearer auth ({unauth.get('www_authenticate')})")
    if "basic" in www_auth and "basic" not in updated.auth_methods:
        updated.auth_methods.append("basic")
        notes.append("Probe WWW-Authenticate header indicates Basic auth")

    # 4. GitHub MCP check (keep official MCP precedence if already set)
    gh_repos = probe.get("github_mcp_repos") or []
    if gh_repos and not updated.api_surface.existing_mcp:
        top = gh_repos[0]
        if top.get("html_url") and top.get("stars", 0) >= 5:
            updated.api_surface.existing_mcp = f"community:{top['html_url']}"
            notes.append(f"Probe found GitHub MCP repo {top['full_name']} ({top['stars']} stars)")

    return updated, notes


def enforce_source_hierarchy(record: AppRecord) -> AppRecord:
    """Sort evidence by official hierarchy and ensure third-party never overrides official docs."""
    ev_sorted = sorted(
        record.evidence,
        key=lambda e: (-SOURCE_PRIORITY[e.source_type], e.url),
    )
    has_official = any(e.source_type != "third_party" for e in ev_sorted)
    updated = record.model_copy(update={"evidence": ev_sorted})
    if not has_official and ev_sorted:
        updated.confidence = min(updated.confidence, 0.55)
        updated.needs_human = True
        if not updated.needs_human_reason:
            updated.needs_human_reason = "Only third-party evidence available; requires official doc confirmation."
    if updated.fetch_failures:
        penalty = 0.08 * min(4, len(updated.fetch_failures))
        updated.confidence = round(max(0.1, min(updated.confidence, 0.95 - penalty)), 2)
    return updated


async def verify_pass2_with_llm(
    *,
    pass1_record: AppRecord,
    probe: dict[str, Any],
    extra_urls: list[str],
    cache: DiskCache,
    llm: AsyncLLMClient,
) -> AppRecord:
    """Run adversarial verification against Pass 1 + probes + fresh docs."""
    # Freeze compact pass1 snapshot on the record
    p1_snapshot = {
        "auth_methods": pass1_record.auth_methods,
        "self_serve": pass1_record.self_serve,
        "api_type": pass1_record.api_surface.type,
        "api_breadth": pass1_record.api_surface.breadth,
        "openapi_spec_url": pass1_record.api_surface.openapi_spec_url,
        "existing_mcp": pass1_record.api_surface.existing_mcp,
        "buildability": pass1_record.buildability,
        "main_blocker": pass1_record.main_blocker,
        "confidence": pass1_record.confidence,
    }

    probe_probed, probe_notes = apply_probe_facts(pass1_record, probe)

    doc_blocks: list[str] = []
    all_urls = list(dict.fromkeys([e.url for e in pass1_record.evidence] + extra_urls))
    for u in all_urls[:5]:
        rec = cache.get(u)
        if rec and rec.get("http_status") == 200 and not rec.get("error"):
            doc_blocks.append(f"=== {u} ===\n{(rec.get('text') or '')[:4500]}")

    if not doc_blocks:
        probe_probed.pass1_verdict = p1_snapshot
        probe_probed.pass2_notes = "No HTTP 200 docs available for adversarial verification; probes applied."
        probe_probed.needs_human = True
        return enforce_source_hierarchy(probe_probed)

    user_prompt = (
        f"App #{pass1_record.id}: {pass1_record.app}\n"
        f"Pass 1 Verdict:\n{json.dumps(p1_snapshot, indent=2)}\n\n"
        f"Stage 3 Live Probe Output:\n{json.dumps(probe, indent=2)[:4000]}\n\n"
        f"Official/Cached Text:\n" + "\n\n".join(doc_blocks)
    )
    out, _ = await llm.complete_json(VERIFIER_SYSTEM_PROMPT, user_prompt, AdversarialRefutationOutput)

    merged = probe_probed.model_copy(deep=True)
    merged.pass1_verdict = p1_snapshot

    if out.corrected_auth_methods:
        merged.auth_methods = out.corrected_auth_methods
    if out.corrected_self_serve:
        merged.self_serve = out.corrected_self_serve
    if out.corrected_api_type:
        merged.api_surface.type = out.corrected_api_type
    if out.corrected_api_breadth:
        merged.api_surface.breadth = out.corrected_api_breadth
    if out.corrected_openapi_spec_url:
        merged.api_surface.openapi_spec_url = out.corrected_openapi_spec_url
    if out.corrected_existing_mcp:
        merged.api_surface.existing_mcp = out.corrected_existing_mcp
    if out.corrected_buildability:
        merged.buildability = out.corrected_buildability
    if out.corrected_main_blocker:
        merged.main_blocker = out.corrected_main_blocker
    if out.corrected_webhooks_supported:
        merged.webhooks_supported = out.corrected_webhooks_supported
    if out.corrected_sandbox_available:
        merged.sandbox_available = out.corrected_sandbox_available
    if out.corrected_rate_limit_notes:
        merged.rate_limit_notes = out.corrected_rate_limit_notes

    extra_ev = ground_evidence_items(out.additional_evidence, cache, pass1_record.hint)
    existing_keys = {(e.url, e.quoted_snippet.lower()) for e in merged.evidence}
    for ev in extra_ev:
        if (ev.url, ev.quoted_snippet.lower()) not in existing_keys:
            merged.evidence.append(ev)

    if out.third_party_conflicts:
        merged.conflicts.extend(out.third_party_conflicts)
        merged.needs_human = True

    if not out.agrees_with_pass1 and out.disagreements:
        merged.pass2_notes = "; ".join(probe_notes + out.disagreements + [out.verifier_summary])
    else:
        merged.pass2_notes = "; ".join(probe_notes + ([out.verifier_summary] if out.verifier_summary else ["Pass 1 corroborated by probes and verifier."]))

    merged.confidence = round(out.confidence, 2)
    merged.needs_human = merged.needs_human or out.needs_human or (len(merged.evidence) == 0)
    if out.needs_human_reason:
        merged.needs_human_reason = out.needs_human_reason

    return enforce_source_hierarchy(merged)
