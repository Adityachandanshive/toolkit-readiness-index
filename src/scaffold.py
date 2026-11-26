"""Generate toolkit scaffolds (tool names + parameters) for Top 3 Build Queue apps."""

from __future__ import annotations

import json
import re
from typing import Any

from src.cache import DiskCache
from src.schema import AppRecord


def _sanitize_tool_name(app: str, method: str, path: str, op_id: str = "") -> str:
    prefix = re.sub(r"[^A-Z0-9]+", "_", app.upper()).strip("_")
    if op_id:
        op_clean = re.sub(r"[^A-Z0-9]+", "_", op_id.upper()).strip("_")
        return f"{prefix}_{op_clean}"[:64]
    path_clean = re.sub(r"[^A-Z0-9]+", "_", path.upper()).strip("_")
    return f"{prefix}_{method.upper()}_{path_clean}"[:64]


def scaffold_from_openapi(record: AppRecord, spec_text: str) -> list[dict[str, Any]]:
    """Extract up to 8 concrete tools + typed parameters from a cached OpenAPI JSON spec."""
    paths: dict[str, Any] = {}
    try:
        spec = json.loads(spec_text)
        if isinstance(spec, dict) and isinstance(spec.get("paths"), dict):
            paths = spec["paths"]
    except Exception:
        # Handle large OpenAPI JSON truncated in cache by scanning complete path blocks in "paths":{...}
        paths_idx = spec_text.find('"paths"')
        if paths_idx != -1:
            brace_start = spec_text.find("{", paths_idx)
            if brace_start != -1:
                decoder = json.JSONDecoder()
                pos = brace_start + 1
                n = len(spec_text)
                while pos < n and len(paths) < 12:
                    while pos < n and spec_text[pos] in " \t\r\n,":
                        pos += 1
                    if pos >= n or spec_text[pos] == "}":
                        break
                    try:
                        path_key, next_pos = decoder.raw_decode(spec_text, pos)
                        pos = next_pos
                        while pos < n and spec_text[pos] in " \t\r\n:":
                            pos += 1
                        methods_obj, next_pos2 = decoder.raw_decode(spec_text, pos)
                        pos = next_pos2
                        if isinstance(path_key, str) and isinstance(methods_obj, dict):
                            paths[path_key] = methods_obj
                    except Exception:
                        break
    if not paths:
        return []

    tools: list[dict[str, Any]] = []
    for path, methods in paths.items():
        if not isinstance(methods, dict):
            continue
        for method, op in methods.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            if not isinstance(op, dict):
                continue
            op_id = str(op.get("operationId") or "")
            summary = str(op.get("summary") or op.get("description") or f"{method.upper()} {path}")[:120]
            params: list[dict[str, str]] = []
            for p in op.get("parameters") or []:
                if isinstance(p, dict) and p.get("name"):
                    ptype = (p.get("schema") or {}).get("type", "string")
                    params.append(
                        {
                            "name": str(p["name"]),
                            "in": str(p.get("in", "query")),
                            "type": str(ptype),
                            "required": "true" if p.get("required") else "false",
                        }
                    )
            req_body = op.get("requestBody") or {}
            if isinstance(req_body, dict) and req_body.get("content"):
                params.append(
                    {
                        "name": "body",
                        "in": "body",
                        "type": "object",
                        "required": "true" if req_body.get("required") else "false",
                    }
                )
            tools.append(
                {
                    "tool_name": _sanitize_tool_name(record.app, method, path, op_id),
                    "method": method.upper(),
                    "path": path,
                    "description": summary,
                    "parameters": params[:6],
                    "source": "openapi_spec",
                }
            )
            if len(tools) >= 8:
                return tools
    return tools


def scaffold_from_docs_fallback(record: AppRecord, cache: DiskCache) -> list[dict[str, Any]]:
    """Derive conservative endpoint scaffold strictly from cached official docs when no OpenAPI JSON exists."""
    endpoints: list[tuple[str, str]] = []
    seen: set[str] = set()
    for ev in record.evidence:
        entry = cache.get(ev.url)
        if not entry or entry.get("http_status") != 200:
            continue
        txt = entry.get("text") or ""
        for m in re.finditer(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[a-zA-Z0-9_./{}-]{2,60})", txt):
            method, path = m.group(1).upper(), m.group(2)
            key = f"{method} {path}"
            if key not in seen:
                seen.add(key)
                endpoints.append((method, path))
            if len(endpoints) >= 6:
                break
        if len(endpoints) >= 6:
            break

    if not endpoints:
        # Minimal auth/health stub marked clearly as doc-derived fallback
        return [
            {
                "tool_name": _sanitize_tool_name(record.app, "GET", "/health_or_account"),
                "method": "GET",
                "path": "(see official docs — no machine-readable OpenAPI spec cached)",
                "description": f"Verify credentials and list primary resources for {record.app}",
                "parameters": [
                    {
                        "name": "auth_credential",
                        "in": "header",
                        "type": "string",
                        "required": "true",
                    }
                ],
                "source": "docs_fallback_no_openapi",
            }
        ]

    tools: list[dict[str, Any]] = []
    for method, path in endpoints:
        path_params = re.findall(r"\{([a-zA-Z0-9_]+)\}", path)
        params = [
            {"name": p, "in": "path", "type": "string", "required": "true"}
            for p in path_params
        ]
        if method in {"POST", "PUT", "PATCH"}:
            params.append({"name": "payload", "in": "body", "type": "object", "required": "true"})
        tools.append(
            {
                "tool_name": _sanitize_tool_name(record.app, method, path),
                "method": method,
                "path": path,
                "description": f"{method} {path} (extracted from cached official documentation)",
                "parameters": params,
                "source": "cached_docs_endpoints",
            }
        )
    return tools


def generate_top3_scaffolds(top3: list[AppRecord], cache: DiskCache) -> list[dict[str, Any]]:
    """Build scaffolds for the top 3 Build Queue apps."""
    scaffolds: list[dict[str, Any]] = []
    for rank, rec in enumerate(top3[:3], start=1):
        tools: list[dict[str, Any]] = []
        spec_url = rec.api_surface.openapi_spec_url
        if spec_url:
            cached_spec = cache.get(spec_url)
            if cached_spec and cached_spec.get("http_status") == 200 and cached_spec.get("text"):
                tools = scaffold_from_openapi(rec, cached_spec["text"])
        if not tools:
            tools = scaffold_from_docs_fallback(rec, cache)
        scaffolds.append(
            {
                "rank": rank,
                "id": rec.id,
                "app": rec.app,
                "readiness_score": rec.readiness_score,
                "auth_methods": rec.auth_methods,
                "openapi_spec_url": spec_url,
                "tools": tools,
            }
        )
    return scaffolds
