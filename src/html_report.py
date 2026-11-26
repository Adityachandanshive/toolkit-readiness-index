"""Generate standalone offline-ready docs/index.html and /llms.txt from computed JSON data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def generate_llms_txt(root: Path, results: dict[str, Any], eval_report: dict[str, Any]) -> None:
    """Emit /llms.txt describing files, schema, scoring formula, and evidence rules."""
    s = results["summary"]
    content = f"""# Toolkit Readiness Index (llms.txt)
> Autonomous research, verification, and build-queue prioritization across {s['total_apps']} SaaS/AI apps for Composio toolkits.

## Key Files
- /apps.csv: Parsed seed list (id, category, app, hint) from ASSIGNMENT.md
- /data/results.json: Aggregated output with summary, top_15_build_queue, top_3_scaffolds, already_covered, and all 100 apps
- /data/apps/<id>.json: Per-app Pydantic-validated JSON records (1..100)
- /data/results_pass1.json: Frozen Stage 2 extraction snapshot BEFORE probes and adversarial verifier
- /data/results_pass2.json: Frozen Stage 5 adversarially verified snapshot
- /data/probes/<id>.json: Raw HTTP probes (/openapi.json, .well-known OAuth/OIDC, unauth API WWW-Authenticate, GitHub MCP)
- /data/eval_report.json: Self-consistency (Pass 1 vs Pass 2), human ground-truth accuracy, error taxonomy, calibration
- /data/ground_truth_template.csv: Blind 25-app stratified sample (seed=42) for human labeling
- /docs/index.html: Self-contained interactive HTML case study (works offline)

## Schema (/data/apps/<id>.json)
- id (int 1..100), app (str), category (str), one_line (str)
- auth_methods (list[oauth2|api_key|basic|bearer_token|other])
- self_serve (free_self_serve|trial|paid_required|admin_approval|partner_gated|contact_sales|unknown)
- api_surface: {{type, breadth, openapi_spec_url, existing_mcp, notes}}
- buildability (ready_now|ready_with_caveats|needs_outreach|not_feasible|unknown), main_blocker (str)
- webhooks_supported (yes|no|unknown), sandbox_available (yes|no|unknown), rate_limit_notes (str)
- composio_toolkit_exists: {{exists (bool), slug (str|null), source (str), fetched_at (ISO8601)}}
- confidence (0..1), evidence[{{url, source_type, http_status=200, fetched_at, quoted_snippet<=25words, content_hash}}]
- fetch_failures[], conflicts[], needs_human (bool), needs_human_reason (str)
- verification_status (human_reviewed|pending_human_review|not_independently_verified)
- readiness_score (0..100), score_breakdown

## Deterministic Scoring Formula (0-100)
Readiness Score = auth_accessibility(20) + self_serve_availability(20) + api_breadth(20) + openapi_spec_availability(15) + existing_mcp(10) + absence_of_blockers(15).
Composio catalog coverage (composio_toolkit_exists.exists) is an EXCLUSION flag for the Build Queue, NOT a positive score signal.

## Current Snapshot Metrics
- Total apps: {s['total_apps']}
- Already covered by Composio (excluded from Build Queue): {s['already_covered_count']}
- Uncovered candidates: {s['uncovered_count']}
- Flagged needs_human: {s['needs_human_count']}
- Human ground-truth status: {eval_report['human_ground_truth']['status']} ({eval_report['human_ground_truth']['human_reviewed_count']}/{eval_report['human_ground_truth']['sample_target']})
"""
    (root / "llms.txt").write_text(content, encoding="utf-8")


def generate_html_report(root: Path, results: dict[str, Any], eval_report: dict[str, Any]) -> Path:
    """Write self-contained offline docs/index.html with all data embedded and computed dynamically."""
    docs_dir = root / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    out_path = docs_dir / "index.html"

    payload = {
        "results": results,
        "eval": eval_report,
    }
    embedded_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Toolkit Readiness Index — Composio AI Product Ops Case Study</title>
  <style>
    :root {{
      --bg: #f8fafc; --surface: #ffffff; --surface2: #f1f5f9; --text: #0f172a;
      --muted: #475569; --border: #e2e8f0; --accent: #2563eb; --accent-soft: #dbeafe;
      --ok: #15803d; --ok-bg: #dcfce7; --warn: #b45309; --warn-bg: #fef3c7;
      --bad: #b91c1c; --bad-bg: #fee2e2; --unk: #475569; --unk-bg: #e2e8f0;
    }}
    [data-theme="dark"] {{
      --bg: #0b1120; --surface: #111827; --surface2: #1e293b; --text: #f1f5f9;
      --muted: #94a3b8; --border: #334155; --accent: #60a5fa; --accent-soft: #1e3a8a;
      --ok: #4ade80; --ok-bg: #14532d; --warn: #fbbf24; --warn-bg: #451a03;
      --bad: #f87171; --bad-bg: #450a0a; --unk: #cbd5e1; --unk-bg: #334155;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
    .wrap {{ max-width: 1220px; margin: 0 auto; padding: 20px 16px 60px; }}
    header {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 20px; }}
    h1 {{ font-size: clamp(1.35rem, 2.5vw, 1.9rem); margin: 0 0 6px; letter-spacing: -0.02em; }}
    .subtitle {{ color: var(--muted); font-size: 0.94rem; margin: 0; max-width: 820px; }}
    .nav {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 20px; }}
    .nav a, .btn {{ text-decoration: none; font-size: 0.84rem; padding: 6px 11px; border-radius: 7px; border: 1px solid var(--border); background: var(--surface); color: var(--text); cursor: pointer; font-weight: 500; }}
    .nav a:hover, .btn:hover {{ border-color: var(--accent); color: var(--accent); }}
    .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px; margin-bottom: 24px; }}
    .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }}
    .kpi .label {{ font-size: 0.78rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi .val {{ font-size: 1.65rem; font-weight: 700; margin-top: 2px; }}
    .kpi .sub {{ font-size: 0.8rem; color: var(--muted); margin-top: 2px; }}
    section {{ margin-top: 30px; }}
    h2 {{ font-size: 1.25rem; margin: 0 0 10px; border-left: 4px solid var(--accent); padding-left: 10px; }}
    h3 {{ font-size: 1rem; margin: 14px 0 8px; }}
    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin-bottom: 14px; }}
    .grid2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; }}
    .grid3 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(270px, 1fr)); gap: 14px; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }}
    .b-ok {{ background: var(--ok-bg); color: var(--ok); }}
    .b-warn {{ background: var(--warn-bg); color: var(--warn); }}
    .b-bad {{ background: var(--bad-bg); color: var(--bad); }}
    .b-unk {{ background: var(--unk-bg); color: var(--unk); }}
    .b-acc {{ background: var(--accent-soft); color: var(--accent); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; }}
    th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }}
    th {{ background: var(--surface2); font-weight: 600; position: sticky; top: 0; }}
    th.sort {{ cursor: pointer; user-select: none; }}
    .table-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); }}
    .controls {{ display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }}
    .controls input, .controls select {{ padding: 7px 10px; border-radius: 7px; border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: 0.85rem; }}
    .bar-row {{ display: flex; align-items: center; gap: 10px; margin: 6px 0; font-size: 0.84rem; }}
    .bar-label {{ width: 185px; flex-shrink: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    .bar-track {{ flex: 1; height: 12px; background: var(--surface2); border-radius: 999px; overflow: hidden; display: flex; }}
    .bar-seg-ok {{ background: #22c55e; }}
    .bar-seg-warn {{ background: #f59e0b; }}
    .bar-seg-bad {{ background: #ef4444; }}
    .bar-seg-unk {{ background: #94a3b8; }}
    .receipt {{ background: var(--surface2); padding: 12px; border-radius: 8px; margin-top: 6px; font-size: 0.82rem; }}
    .quote {{ border-left: 3px solid var(--accent); padding-left: 8px; margin: 4px 0; font-style: italic; }}
    code, pre {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.81rem; }}
    pre {{ background: var(--surface2); padding: 12px; border-radius: 8px; overflow-x: auto; }}
    .flow {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}
    .flow-step {{ background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; padding: 8px 12px; font-size: 0.82rem; }}
    .muted {{ color: var(--muted); }}
    .note-box {{ border-left: 4px solid var(--warn); background: var(--surface2); padding: 10px 14px; border-radius: 6px; font-size: 0.86rem; margin-bottom: 12px; }}
  </style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Toolkit Readiness Index: From 100 Apps to 15 Build Decisions</h1>
      <p class="subtitle">Autonomous, evidence-grounded technical readiness evaluation for Composio toolkits. Every verdict cites verified HTTP 200 snippets (&le;25 words) or records <code>unknown</code> + <code>needs_human</code> honestly.</p>
    </div>
    <button class="btn" id="themeBtn" onclick="toggleTheme()">Toggle Dark/Light</button>
  </header>

  <nav class="nav">
    <a href="#queue">Top-15 Build Queue</a>
    <a href="#scaffolds">Top-3 Scaffolds</a>
    <a href="#patterns">Patterns &amp; Coverage</a>
    <a href="#matrix">100-App Matrix</a>
    <a href="#agent">Agent &amp; Human Escalations</a>
    <a href="#verification">Verification &amp; Eval</a>
    <a href="#proof">Live Proof &amp; Limitations</a>
  </nav>

  <div class="kpis" id="kpis"></div>

  <section id="queue">
    <h2>Top-15 Build Queue (Uncovered by Composio)</h2>
    <div class="note-box" id="queueNote"></div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Rank</th><th>App</th><th>Category</th><th>Score</th>
            <th>Auth</th><th>Self-Serve</th><th>API Surface</th><th>Main Blocker</th><th>Demand Signal</th>
          </tr>
        </thead>
        <tbody id="queueBody"></tbody>
      </table>
    </div>
  </section>

  <section id="scaffolds">
    <h2>Top-3 Toolkit Scaffolds (Derived from OpenAPI / Cached Docs)</h2>
    <div class="grid3" id="scaffoldsGrid"></div>
  </section>

  <section id="patterns">
    <h2>Patterns Across 100 Apps</h2>
    <div class="grid2">
      <div class="card"><h3>Dominant Auth Methods</h3><div id="authChart"></div></div>
      <div class="card"><h3>Buildability Distribution</h3><div id="buildChart"></div></div>
      <div class="card"><h3>Self-Serve vs Gated by Category</h3><div id="catChart"></div></div>
      <div class="card"><h3>Composio Coverage &amp; Existing MCPs</h3><div id="covSummary"></div></div>
    </div>
  </section>

  <section id="matrix">
    <h2>Full 100-App Findings Matrix (Click any row for Evidence Receipts)</h2>
    <div class="controls">
      <input id="fSearch" type="search" placeholder="Search app, blocker, auth..." oninput="renderMatrix()" />
      <select id="fCat" onchange="renderMatrix()"><option value="">All Categories</option></select>
      <select id="fBuild" onchange="renderMatrix()">
        <option value="">All Buildability</option>
        <option value="ready_now">ready_now</option>
        <option value="ready_with_caveats">ready_with_caveats</option>
        <option value="needs_outreach">needs_outreach</option>
        <option value="not_feasible">not_feasible</option>
        <option value="unknown">unknown</option>
      </select>
      <select id="fCov" onchange="renderMatrix()">
        <option value="">All Coverage</option>
        <option value="uncovered">Uncovered (Build Candidates)</option>
        <option value="covered">Already Covered by Composio</option>
      </select>
      <select id="fVer" onchange="renderMatrix()">
        <option value="">All Verification</option>
        <option value="human_reviewed">human_reviewed</option>
        <option value="pending_human_review">pending_human_review</option>
        <option value="not_independently_verified">not_independently_verified</option>
      </select>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th class="sort" onclick="sortMatrix('id')"># &#8597;</th>
            <th class="sort" onclick="sortMatrix('app')">App &#8597;</th>
            <th>Category</th>
            <th class="sort" onclick="sortMatrix('score')">Score &#8597;</th>
            <th>Auth</th>
            <th>Self-Serve</th>
            <th>API Surface</th>
            <th>Buildability</th>
            <th>Composio</th>
            <th class="sort" onclick="sortMatrix('confidence')">Conf &#8597;</th>
            <th>Verification</th>
          </tr>
        </thead>
        <tbody id="matrixBody"></tbody>
      </table>
    </div>
  </section>

  <section id="agent">
    <h2>The Agent Pipeline &amp; Where Humans Were Needed</h2>
    <div class="card">
      <div class="flow">
        <div class="flow-step"><strong>1. Discover</strong><br/><span class="muted">Official doc &amp; portal URLs</span></div>
        <span>&rarr;</span>
        <div class="flow-step"><strong>2. Fetch &amp; Cache</strong><br/><span class="muted">robots.txt + SHA-256 /cache</span></div>
        <span>&rarr;</span>
        <div class="flow-step"><strong>3. Pass 1 Extract</strong><br/><span class="muted">&le;25w quotes; freeze pass1</span></div>
        <span>&rarr;</span>
        <div class="flow-step"><strong>4. Live Probes</strong><br/><span class="muted">/openapi.json, .well-known, 401</span></div>
        <span>&rarr;</span>
        <div class="flow-step"><strong>5. Adversarial Pass 2</strong><br/><span class="muted">Refute Pass 1; flag conflicts</span></div>
        <span>&rarr;</span>
        <div class="flow-step"><strong>6. Score &amp; Sample</strong><br/><span class="muted">0-100 rubric + 25 blind sample</span></div>
      </div>
      <div id="humanList" style="margin-top:14px;"></div>
    </div>
  </section>

  <section id="verification">
    <h2>Verification: Self-Consistency, Human Eval &amp; Error Taxonomy</h2>
    <div class="grid2">
      <div class="card">
        <h3>Agent Self-Consistency (Pass 1 vs Pass 2, all N=100)</h3>
        <div id="consistencyBox"></div>
      </div>
      <div class="card">
        <h3>Human Ground-Truth Accuracy (25-App Stratified Sample, seed=42)</h3>
        <div id="humanEvalBox"></div>
      </div>
    </div>
    <div class="grid2">
      <div class="card"><h3>Error Taxonomy &amp; Calibration</h3><div id="taxonomyBox"></div></div>
      <div class="card"><h3>Pass 1 &rarr; Pass 2 Refutations &amp; Apps That Defeated the Agent</h3><div id="defeatedBox"></div></div>
    </div>
  </section>

  <section id="proof">
    <h2>Live Proof, Reproducibility &amp; Honest Limitations</h2>
    <div class="card">
      <p>Every cited URL was fetched in this run, stored in <code>/cache/pages/</code> with SHA-256 hash and timestamp, and paired with raw HTTP probe outputs in <code>/data/probes/</code>. You can reproduce every verdict, score, queue, and this page without network or LLM calls.</p>
      <pre>python run.py --app "Stripe"        # Run single app live
python run.py --all                 # Run all 100 apps (resumable checkpoints)
python run.py --all --offline       # Deterministically rebuild from /cache + /data/probes
python eval.py                      # Recompute Pass1/Pass2/Human accuracy + denominators
pytest                              # Schema, scoring, and failed-fetch evidence tests</pre>
      <h3>Honest Limitations &amp; Assumptions</h3>
      <ul id="limitationsList">
        <li><strong>Technical readiness &ne; market demand:</strong> The Build Queue ranks apps by technical ease of integration and self-serve access. Business priority requires separate customer-demand weighting.</li>
        <li><strong>JS-rendered SPAs &amp; bot walls:</strong> Docs behind heavy client-side React/Cloudflare gates without static HTML or OpenAPI endpoints are recorded in <code>fetch_failures</code> and escalated to <code>needs_human=true</code> rather than guessed.</li>
        <li><strong>Composio catalog check:</strong> Without <code>COMPOSIO_API_KEY</code> in <code>.env</code>, coverage uses Composio's public <code>docs.composio.dev/sitemap.xml</code> + <code>managed-auth.md</code> snapshot (cached with timestamp).</li>
        <li><strong>No paid accounts:</strong> Self-serve vs gated status is inferred strictly from public pricing, signup, and developer portal pages; gated APIs are marked honestly.</li>
      </ul>
    </div>
  </section>
</div>

<script id="embedded-data" type="application/json">{embedded_json}</script>
<script>
const DATA = JSON.parse(document.getElementById("embedded-data").textContent);
const APPS = DATA.results.apps || [];
const QUEUE = DATA.results.top_15_build_queue || [];
const SCAFFOLDS = DATA.results.top_3_scaffolds || [];
const COVERED = DATA.results.already_covered || [];
const EVAL = DATA.eval || {{}};
let sortKey = "score", sortDir = -1;
const expanded = new Set();

function toggleTheme() {{
  const html = document.documentElement;
  html.setAttribute("data-theme", html.getAttribute("data-theme") === "dark" ? "light" : "dark");
}}

function badge(val) {{
  const map = {{
    ready_now: "b-ok", free_self_serve: "b-ok", human_reviewed: "b-ok",
    ready_with_caveats: "b-warn", trial: "b-warn", paid_required: "b-warn", admin_approval: "b-warn", pending_human_review: "b-warn",
    needs_outreach: "b-bad", not_feasible: "b-bad", partner_gated: "b-bad", contact_sales: "b-bad",
    unknown: "b-unk", not_independently_verified: "b-unk"
  }};
  return `<span class="badge ${{map[val] || 'b-unk'}}">${{esc(val)}}</span>`;
}}

function esc(s) {{
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}}

function renderKPIs() {{
  const total = APPS.length;
  const accessibleApi = APPS.filter(a => ["rest","graphql","rest_and_graphql","rpc_or_sdk"].includes(a.api_surface?.type)).length;
  const selfServe = APPS.filter(a => ["free_self_serve","trial"].includes(a.self_serve)).length;
  const blockerCounts = {{}};
  APPS.forEach(a => {{
    const b = (a.main_blocker || "none").trim();
    if (b && b !== "none") blockerCounts[b] = (blockerCounts[b] || 0) + 1;
  }});
  const topBlocker = Object.entries(blockerCounts).sort((a,b)=>b[1]-a[1])[0] || ["none", 0];
  const needsHuman = APPS.filter(a => a.needs_human).length;
  const pct = n => total ? ((n/total)*100).toFixed(1) + "%" : "0%";
  document.getElementById("kpis").innerHTML = `
    <div class="kpi"><div class="label">Apps Researched</div><div class="val">${{total}}</div><div class="sub">10 categories &middot; ${{COVERED.length}} already in Composio</div></div>
    <div class="kpi"><div class="label">Accessible Public API</div><div class="val">${{pct(accessibleApi)}}</div><div class="sub">${{accessibleApi}}/${{total}} (REST / GraphQL / RPC)</div></div>
    <div class="kpi"><div class="label">Self-Serve Access</div><div class="val">${{pct(selfServe)}}</div><div class="sub">${{selfServe}}/${{total}} free or self-serve trial</div></div>
    <div class="kpi"><div class="label">Most Common Blocker</div><div class="val" style="font-size:1.1rem">${{esc(topBlocker[0])}}</div><div class="sub">${{topBlocker[1]}}/${{total}} apps affected</div></div>
    <div class="kpi"><div class="label">Needs Human Review</div><div class="val">${{needsHuman}}/${{total}}</div><div class="sub">Honest escalations (no fabricated claims)</div></div>
  `;
}}

function renderQueue() {{
  document.getElementById("queueNote").textContent = DATA.results.build_queue_note;
  document.getElementById("queueBody").innerHTML = QUEUE.map((a, idx) => `
    <tr>
      <td><strong>#${{idx+1}}</strong></td>
      <td><strong>${{esc(a.app)}}</strong><br/><span class="muted" style="font-size:0.77rem">${{esc(a.one_line)}}</span></td>
      <td>${{esc(a.category)}}</td>
      <td><strong>${{a.readiness_score}}</strong>/100</td>
      <td>${{(a.auth_methods||[]).map(esc).join(", ") || "unknown"}}</td>
      <td>${{badge(a.self_serve)}}</td>
      <td><code>${{esc(a.api_surface?.type)}}</code> (${{esc(a.api_surface?.breadth)}})${{a.api_surface?.openapi_spec_url ? '<br/><span class="badge b-acc">OpenAPI</span>' : ''}}</td>
      <td>${{esc(a.main_blocker)}}</td>
      <td>${{a.demand_signal ? `<span class="badge b-acc">${{esc(a.demand_signal)}}</span>` : '<span class="muted">&mdash;</span>'}}</td>
    </tr>
  `).join("");
}}

function renderScaffolds() {{
  document.getElementById("scaffoldsGrid").innerHTML = SCAFFOLDS.map(sc => `
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <strong>#${{sc.rank}} ${{esc(sc.app)}}</strong>
        <span class="badge b-ok">${{sc.readiness_score}}/100</span>
      </div>
      <div class="muted" style="font-size:0.8rem;margin:4px 0 8px;">Auth: ${{(sc.auth_methods||[]).join(", ")}} &middot; Spec: ${{sc.openapi_spec_url ? `<a href="${{esc(sc.openapi_spec_url)}}" target="_blank">OpenAPI</a>` : 'cached docs fallback'}}</div>
      ${{(sc.tools||[]).slice(0,5).map(t => `
        <div style="border-top:1px solid var(--border);padding:6px 0;font-size:0.8rem">
          <code>${{esc(t.tool_name)}}</code> <span class="muted">(${{esc(t.method)}} ${{esc(t.path)}})</span>
          <div class="muted">Params: ${{(t.parameters||[]).map(p=>`<code>${{esc(p.name)}}:${{esc(p.type)}}</code>`).join(", ") || "none"}}</div>
        </div>
      `).join("")}}
    </div>
  `).join("");
}}

function renderPatterns() {{
  const total = APPS.length || 1;
  const authC = {{}};
  APPS.forEach(a => (a.auth_methods?.length ? a.auth_methods : ["unknown"]).forEach(m => authC[m] = (authC[m]||0)+1));
  document.getElementById("authChart").innerHTML = Object.entries(authC).sort((a,b)=>b[1]-a[1]).map(([k,v]) => `
    <div class="bar-row"><span class="bar-label">${{esc(k)}}</span><div class="bar-track"><div class="bar-seg-ok" style="width:${{(v/total)*100}}%"></div></div><span>${{v}}</span></div>
  `).join("");

  const bC = {{}};
  APPS.forEach(a => bC[a.buildability] = (bC[a.buildability]||0)+1);
  const segClass = {{ready_now:"bar-seg-ok", ready_with_caveats:"bar-seg-warn", needs_outreach:"bar-seg-bad", not_feasible:"bar-seg-bad", unknown:"bar-seg-unk"}};
  document.getElementById("buildChart").innerHTML = Object.entries(bC).sort((a,b)=>b[1]-a[1]).map(([k,v]) => `
    <div class="bar-row"><span class="bar-label">${{esc(k)}}</span><div class="bar-track"><div class="${{segClass[k]||'bar-seg-unk'}}" style="width:${{(v/total)*100}}%"></div></div><span>${{v}} (${{((v/total)*100).toFixed(0)}}%)</span></div>
  `).join("");

  const cats = {{}};
  APPS.forEach(a => {{
    cats[a.category] = cats[a.category] || {{ss:0, paid:0, gated:0, unk:0, total:0}};
    cats[a.category].total++;
    if (["free_self_serve","trial"].includes(a.self_serve)) cats[a.category].ss++;
    else if (a.self_serve === "paid_required") cats[a.category].paid++;
    else if (["admin_approval","partner_gated","contact_sales"].includes(a.self_serve)) cats[a.category].gated++;
    else cats[a.category].unk++;
  }});
  document.getElementById("catChart").innerHTML = Object.entries(cats).map(([c,v]) => `
    <div class="bar-row" title="Self-serve:${{v.ss}} Paid:${{v.paid}} Gated:${{v.gated}} Unknown:${{v.unk}}">
      <span class="bar-label">${{esc(c)}}</span>
      <div class="bar-track">
        <div class="bar-seg-ok" style="width:${{(v.ss/v.total)*100}}%"></div>
        <div class="bar-seg-warn" style="width:${{(v.paid/v.total)*100}}%"></div>
        <div class="bar-seg-bad" style="width:${{(v.gated/v.total)*100}}%"></div>
        <div class="bar-seg-unk" style="width:${{(v.unk/v.total)*100}}%"></div>
      </div>
      <span>${{v.ss}}/${{v.total}}</span>
    </div>
  `).join("") + `<p class="muted" style="font-size:0.76rem;margin-top:6px">Green: free/trial self-serve &middot; Amber: paid plan &middot; Red: admin/partner/sales gated &middot; Gray: unknown</p>`;

  const mcpApps = APPS.filter(a => a.api_surface?.existing_mcp);
  const officialMcp = mcpApps.filter(a => (a.api_surface.existing_mcp||"").startsWith("official:"));
  document.getElementById("covSummary").innerHTML = `
    <p><strong>Already covered by Composio (excluded from Build Queue):</strong> ${{COVERED.length}}/100<br/>
    <span class="muted" style="font-size:0.82rem">Source: ${{esc(DATA.results.composio_catalog_source)}}</span></p>
    <p><strong>Uncovered Build Queue candidates:</strong> ${{100 - COVERED.length}}/100</p>
    <p><strong>Existing MCP servers detected:</strong> ${{mcpApps.length}}/100 (${{officialMcp.length}} official, ${{mcpApps.length - officialMcp.length}} community GitHub)</p>
    <div style="max-height:110px;overflow:auto;font-size:0.8rem" class="muted">Covered slugs: ${{COVERED.map(c=>`<code>${{esc(c.composio_toolkit_exists?.slug)}}</code>`).join(", ")}}</div>
  `;
}}

function populateCategoryFilter() {{
  const sel = document.getElementById("fCat");
  [...new Set(APPS.map(a=>a.category))].sort().forEach(c => {{
    const opt = document.createElement("option");
    opt.value = c; opt.textContent = c; sel.appendChild(opt);
  }});
}}

function sortMatrix(k) {{
  if (sortKey === k) sortDir *= -1;
  else {{ sortKey = k; sortDir = k === "id" || k === "app" ? 1 : -1; }}
  renderMatrix();
}}

function toggleRow(id) {{
  if (expanded.has(id)) expanded.delete(id); else expanded.add(id);
  renderMatrix();
}}

function renderMatrix() {{
  const q = document.getElementById("fSearch").value.toLowerCase();
  const fCat = document.getElementById("fCat").value;
  const fBuild = document.getElementById("fBuild").value;
  const fCov = document.getElementById("fCov").value;
  const fVer = document.getElementById("fVer").value;

  let rows = APPS.filter(a => {{
    if (fCat && a.category !== fCat) return false;
    if (fBuild && a.buildability !== fBuild) return false;
    if (fCov === "covered" && !a.composio_toolkit_exists?.exists) return false;
    if (fCov === "uncovered" && a.composio_toolkit_exists?.exists) return false;
    if (fVer && a.verification_status !== fVer) return false;
    if (q) {{
      const hay = `${{a.app}} ${{a.category}} ${{a.one_line}} ${{a.main_blocker}} ${{(a.auth_methods||[]).join(" ")}}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});

  rows.sort((a,b) => {{
    if (sortKey === "score") return (a.readiness_score - b.readiness_score) * sortDir;
    if (sortKey === "confidence") return (a.confidence - b.confidence) * sortDir;
    if (sortKey === "app") return a.app.localeCompare(b.app) * sortDir;
    return (a.id - b.id) * sortDir;
  }});

  document.getElementById("matrixBody").innerHTML = rows.map(a => {{
    const isExp = expanded.has(a.id);
    const main = `<tr style="cursor:pointer" onclick="toggleRow(${{a.id}})">
      <td>${{a.id}}</td>
      <td><strong>${{esc(a.app)}}</strong>${{a.needs_human ? ' <span class="badge b-warn">human</span>' : ''}}</td>
      <td>${{esc(a.category)}}</td>
      <td><strong>${{a.readiness_score}}</strong></td>
      <td>${{(a.auth_methods||[]).map(esc).join(", ") || "unknown"}}</td>
      <td>${{badge(a.self_serve)}}</td>
      <td><code>${{esc(a.api_surface?.type)}}</code>/${{esc(a.api_surface?.breadth)}}</td>
      <td>${{badge(a.buildability)}}</td>
      <td>${{a.composio_toolkit_exists?.exists ? `<span class="badge b-acc">covered:${{esc(a.composio_toolkit_exists.slug)}}</span>` : '<span class="muted">no</span>'}}</td>
      <td>${{Number(a.confidence).toFixed(2)}}</td>
      <td>${{badge(a.verification_status)}}</td>
    </tr>`;
    if (!isExp) return main;
    const evHtml = (a.evidence||[]).map(e => `
      <div class="quote">"${{esc(e.quoted_snippet)}}" &mdash; <a href="${{esc(e.url)}}" target="_blank" rel="noopener">${{esc(e.url)}}</a> (<code>${{esc(e.source_type)}}</code>, HTTP ${{e.http_status}}, fetched ${{esc(e.fetched_at)}})</div>
    `).join("") || '<div class="muted">No verified HTTP 200 evidence snippets.</div>';
    const failHtml = (a.fetch_failures||[]).map(f => `<li><code>${{esc(f.http_status ?? 'ERR')}}</code> ${{esc(f.url)}} &mdash; ${{esc(f.reason)}}</li>`).join("");
    const detail = `<tr><td colspan="11"><div class="receipt">
      <strong>Summary:</strong> ${{esc(a.one_line)}}<br/>
      <strong>Webhooks:</strong> ${{esc(a.webhooks_supported)}} &middot; <strong>Sandbox:</strong> ${{esc(a.sandbox_available)}} &middot; <strong>Rate limits:</strong> ${{esc(a.rate_limit_notes)}} &middot; <strong>Blocker:</strong> ${{esc(a.main_blocker)}}<br/>
      ${{a.api_surface?.openapi_spec_url ? `<strong>OpenAPI:</strong> <a href="${{esc(a.api_surface.openapi_spec_url)}}" target="_blank">${{esc(a.api_surface.openapi_spec_url)}}</a><br/>` : ''}}
      ${{a.api_surface?.existing_mcp ? `<strong>Existing MCP:</strong> <code>${{esc(a.api_surface.existing_mcp)}}</code><br/>` : ''}}
      ${{a.pass2_notes ? `<strong>Pass 2 Verifier Notes:</strong> ${{esc(a.pass2_notes)}}<br/>` : ''}}
      ${{a.needs_human_reason ? `<strong>Human Escalation Reason:</strong> ${{esc(a.needs_human_reason)}}<br/>` : ''}}
      ${{(a.conflicts||[]).length ? `<strong>Conflicts:</strong> ${{a.conflicts.map(esc).join("; ")}}<br/>` : ''}}
      <strong>Verified Evidence Receipts:</strong>${{evHtml}}
      ${{failHtml ? `<strong>Fetch Failures (never counted as evidence):</strong><ul>${{failHtml}}</ul>` : ''}}
    </div></td></tr>`;
    return main + detail;
  }}).join("");
}}

function renderVerification() {{
  const sc = EVAL.self_consistency_pass1_vs_pass2 || {{}};
  const scRows = Object.entries(sc.per_field || {{}}).map(([f, s]) => `
    <tr><td>${{esc(f)}}</td><td>${{s.matches}}/${{s.denominator}}</td><td>${{s.rate !== null ? (s.rate*100).toFixed(1)+'%' : 'N/A'}}</td></tr>
  `).join("");
  document.getElementById("consistencyBox").innerHTML = `
    <p class="muted" style="font-size:0.85rem">Measures how often Stage 5 (live probes + adversarial verifier) disagreed with Stage 2 (Pass 1 docs-only extraction). Updated apps: <strong>${{sc.apps_changed_count || 0}}/${{sc.denominator || 0}}</strong>.</p>
    <table><thead><tr><th>Field</th><th>Agreement</th><th>Rate</th></tr></thead><tbody>${{scRows}}</tbody></table>
  `;

  const hg = EVAL.human_ground_truth || {{}};
  const stageRows = [];
  for (const [st, fields] of Object.entries(hg.stages || {{}})) {{
    for (const [f, s] of Object.entries(fields)) {{
      stageRows.push(`<tr><td>${{esc(st)}}</td><td>${{esc(f)}}</td><td>${{s.correct ?? 'pending'}}/${{s.denominator}}</td><td>${{s.accuracy !== null ? (s.accuracy*100).toFixed(1)+'%' : '<span class="badge b-warn">pending</span>'}}</td></tr>`);
    }}
  }}
  document.getElementById("humanEvalBox").innerHTML = `
    <p>Status: ${{badge(hg.status === 'complete' ? 'human_reviewed' : 'pending_human_review')}} &middot; Reviewed: <strong>${{hg.human_reviewed_count || 0}}/${{hg.sample_target || 25}}</strong></p>
    ${{hg.human_reviewed_count === 0 ? '<p class="muted" style="font-size:0.83rem">Human labels are intentionally blank until reviewed via <code>data/label_tool.html</code> or <code>data/ground_truth_template.csv</code>, then re-run <code>python eval.py</code>.</p>' : ''}}
    <table><thead><tr><th>Stage</th><th>Field</th><th>Score</th><th>Accuracy</th></tr></thead><tbody>${{stageRows.join("")}}</tbody></table>
  `;

  const tax = Object.entries(hg.error_taxonomy || {{}});
  const cal = hg.confidence_calibration || [];
  document.getElementById("taxonomyBox").innerHTML = `
    <p><strong>Error Taxonomy:</strong> ${{tax.length ? tax.map(([k,v])=>`${{esc(k)}} (${{v}})`).join(", ") : '<span class="muted">Pending human ground-truth labels (0/25 reviewed)</span>'}}</p>
    <p><strong>Confidence Calibration:</strong> ${{cal.length ? cal.map(c=>`${{c.bucket}}: ${{c.correct}}/${{c.denominator}}`).join(" | ") : '<span class="muted">Pending human ground-truth labels</span>'}}</p>
    <p class="muted" style="font-size:0.82rem">Pre-label confidence distribution across all 100 apps: High (&ge;0.75): ${{APPS.filter(a=>a.confidence>=0.75).length}}/100 &middot; Medium (0.50-0.74): ${{APPS.filter(a=>a.confidence>=0.5 && a.confidence<0.75).length}}/100 &middot; Low (&lt;0.50): ${{APPS.filter(a=>a.confidence<0.5).length}}/100.</p>
  `;

  const def = EVAL.defeated_or_needs_human || {{apps:[]}};
  const changed = (sc.changed_apps || []).slice(0, 8);
  document.getElementById("defeatedBox").innerHTML = `
    <p><strong>Pass 1 &rarr; Pass 2 Corrections (sample):</strong></p>
    <ul style="font-size:0.82rem;margin-top:4px">${{changed.map(c=>`<li><strong>#${{c.id}} ${{esc(c.app)}}</strong>: ${{Object.keys(c.changes).join(", ")}} &mdash; <span class="muted">${{esc(c.pass2_notes)}}</span></li>`).join("") || '<li class="muted">None</li>'}}</ul>
    <p><strong>Apps Flagged <code>needs_human</code> (${{def.count || 0}}/${{def.denominator || 100}}):</strong></p>
    <ul style="font-size:0.82rem;max-height:180px;overflow:auto">${{(def.apps||[]).map(d=>`<li><strong>#${{d.id}} ${{esc(d.app)}}</strong> (${{esc(d.buildability)}}, conf ${{d.confidence}}): ${{esc(d.needs_human_reason)}}</li>`).join("")}}</ul>
  `;

  document.getElementById("humanList").innerHTML = `
    <h3>Human Escalations (${{def.count || 0}}/${{APPS.length}})</h3>
    <p class="muted" style="font-size:0.84rem">Apps escalated because official docs failed to fetch (JS/bot wall, 403/404), lacked public auth/pricing evidence, or triggered third-party/probe conflicts.</p>
  `;
}}

renderKPIs();
renderQueue();
renderScaffolds();
renderPatterns();
populateCategoryFilter();
renderMatrix();
renderVerification();
</script>
</body>
</html>"""
    out_path.write_text(html, encoding="utf-8")
    return out_path
