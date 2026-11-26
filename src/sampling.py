"""Blind stratified 25-app ground-truth sampler + CSV template + local HTML labeling tool."""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path
from typing import Any

from src.schema import AppRecord

SAMPLE_SEED = 42
SAMPLE_SIZE = 25


def stratified_sample(records: list[AppRecord], n: int = SAMPLE_SIZE, seed: int = SAMPLE_SEED) -> list[AppRecord]:
    """Select n apps stratified across all 10 categories using a fixed random seed."""
    rng = random.Random(seed)
    by_cat: dict[str, list[AppRecord]] = {}
    for r in records:
        by_cat.setdefault(r.category, []).append(r)

    cats = sorted(by_cat.keys())
    selected: list[AppRecord] = []
    # First pass: 2 apps per category = 20 apps across 10 categories
    remaining_pool: list[AppRecord] = []
    for cat in cats:
        group = sorted(by_cat[cat], key=lambda x: x.id)
        rng.shuffle(group)
        selected.extend(group[:2])
        remaining_pool.extend(group[2:])

    # Second pass: pick 5 more across distinct categories (shuffled) to reach 25
    rng.shuffle(cats)
    picked_extra_cats = set(cats[: max(0, n - len(selected))])
    for cat in sorted(picked_extra_cats):
        candidates = [r for r in remaining_pool if r.category == cat]
        if candidates:
            selected.append(candidates[0])

    selected.sort(key=lambda x: x.id)
    return selected[:n]


def write_ground_truth_artifacts(records: list[AppRecord], data_dir: Path) -> list[int]:
    """Write sample_25.json, BLANK ground_truth_template.csv, and standalone label_tool.html."""
    sample = stratified_sample(records)
    sample_ids = [r.id for r in sample]

    (data_dir / "sample_25.json").write_text(
        json.dumps(
            {
                "seed": SAMPLE_SEED,
                "sample_size": len(sample),
                "strategy": "Stratified across all 10 categories (2 per category + 5 across 5 categories)",
                "app_ids": sample_ids,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # IMPORTANT: Never overwrite existing human labels if the user already started labeling!
    csv_path = data_dir / "ground_truth_template.csv"
    existing_labels: dict[int, dict[str, str]] = {}
    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                try:
                    existing_labels[int(row["id"])] = row
                except Exception:
                    pass

    fieldnames = [
        "id",
        "category",
        "app",
        "docs_links",
        "human_auth_methods",
        "human_self_serve",
        "human_api_surface_type",
        "human_buildability",
        "human_error_type",
        "human_notes",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in sample:
            prev = existing_labels.get(r.id, {})
            docs_links = " | ".join(dict.fromkeys([e.url for e in r.evidence] + [ff.url for ff in r.fetch_failures[:2]]))
            writer.writerow(
                {
                    "id": r.id,
                    "category": r.category,
                    "app": r.app,
                    "docs_links": docs_links,
                    # Always BLANK unless the human already filled them in ground_truth_template.csv
                    "human_auth_methods": prev.get("human_auth_methods", ""),
                    "human_self_serve": prev.get("human_self_serve", ""),
                    "human_api_surface_type": prev.get("human_api_surface_type", ""),
                    "human_buildability": prev.get("human_buildability", ""),
                    "human_error_type": prev.get("human_error_type", ""),
                    "human_notes": prev.get("human_notes", ""),
                }
            )

    # Local offline HTML labeling tool (never pre-populates agent answers as human labels!)
    rows_payload = [
        {
            "id": r.id,
            "category": r.category,
            "app": r.app,
            "hint": r.hint,
            "docs_links": list(dict.fromkeys([e.url for e in r.evidence] + [ff.url for ff in r.fetch_failures[:2]])),
        }
        for r in sample
    ]
    html = _build_labeling_html(rows_payload)
    (data_dir / "label_tool.html").write_text(html, encoding="utf-8")
    return sample_ids


def _build_labeling_html(rows: list[dict[str, Any]]) -> str:
    payload_json = json.dumps(rows, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Blind Ground-Truth Labeling Tool (25 Stratified Apps)</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 24px auto; max-width: 1120px; padding: 0 16px; background: #0f172a; color: #e2e8f0; }}
    h1 {{ margin-bottom: 6px; }}
    .note {{ color: #94a3b8; margin-bottom: 18px; font-size: 14px; }}
    .bar {{ display: flex; gap: 12px; align-items: center; margin-bottom: 16px; flex-wrap: wrap; }}
    button {{ background: #3b82f6; color: white; border: none; padding: 9px 14px; border-radius: 8px; cursor: pointer; font-weight: 600; }}
    button.secondary {{ background: #334155; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 14px 16px; margin-bottom: 12px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 10px; margin-top: 10px; }}
    label {{ display: flex; flex-direction: column; font-size: 12px; color: #94a3b8; gap: 4px; }}
    select, input {{ background: #0f172a; color: #f8fafc; border: 1px solid #475569; border-radius: 6px; padding: 6px 8px; font-size: 13px; }}
    a {{ color: #60a5fa; font-size: 12px; margin-right: 10px; word-break: break-all; }}
  </style>
</head>
<body>
  <h1>Blind Ground-Truth Labeling Tool (n=25, seed=42)</h1>
  <p class="note">Agent verdicts are intentionally hidden so labeling is blind. Inspect the official docs links, label each field, then click <strong>Export ground_truth_template.csv</strong> and replace <code>data/ground_truth_template.csv</code> before running <code>python eval.py</code>.</p>
  <div class="bar">
    <button onclick="exportCSV()">Export ground_truth_template.csv</button>
    <button class="secondary" onclick="clearAll()">Clear Saved Draft</button>
    <span id="progress">0 / 25 labeled</span>
  </div>
  <div id="list"></div>
  <script>
    const APPS = {payload_json};
    const STORAGE_KEY = "tri_ground_truth_v1";
    const state = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{{}}");

    function save() {{
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
      const done = APPS.filter(a => {{
        const s = state[a.id] || {{}};
        return s.human_auth_methods && s.human_self_serve && s.human_api_surface_type && s.human_buildability;
      }}).length;
      document.getElementById("progress").textContent = `${{done}} / ${{APPS.length}} labeled`;
    }}

    function updateField(id, field, val) {{
      state[id] = state[id] || {{}};
      state[id][field] = val;
      save();
    }}

    function clearAll() {{
      if (confirm("Clear local labeling draft?")) {{
        localStorage.removeItem(STORAGE_KEY);
        location.reload();
      }}
    }}

    function csvEscape(v) {{
      const s = String(v ?? "");
      return '"' + s.replace(/"/g, '""') + '"';
    }}

    function exportCSV() {{
      const cols = ["id","category","app","docs_links","human_auth_methods","human_self_serve","human_api_surface_type","human_buildability","human_error_type","human_notes"];
      const lines = [cols.join(",")];
      for (const a of APPS) {{
        const s = state[a.id] || {{}};
        lines.push([
          a.id,
          a.category,
          a.app,
          a.docs_links.join(" | "),
          s.human_auth_methods || "",
          s.human_self_serve || "",
          s.human_api_surface_type || "",
          s.human_buildability || "",
          s.human_error_type || "",
          s.human_notes || ""
        ].map(csvEscape).join(","));
      }}
      const blob = new Blob([lines.join("\\n")], {{ type: "text/csv;charset=utf-8" }});
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "ground_truth_template.csv";
      link.click();
    }}

    function sel(id, field, opts) {{
      const cur = (state[id] && state[id][field]) || "";
      return `<select onchange="updateField(${{id}}, '${{field}}', this.value)">
        <option value="">-- select --</option>
        ${{opts.map(o => `<option value="${{o}}" ${{cur === o ? "selected" : ""}}>${{o}}</option>`).join("")}}
      </select>`;
    }}

    document.getElementById("list").innerHTML = APPS.map(a => {{
      const s = state[a.id] || {{}};
      const links = a.docs_links.map(u => `<a href="${{u}}" target="_blank" rel="noopener">${{u}}</a>`).join("");
      return `<div class="card">
        <div><strong>#${{a.id}} ${{a.app}}</strong> &middot; <span>${{a.category}}</span> &middot; <code>${{a.hint}}</code></div>
        <div style="margin-top:6px;">${{links || "No cached HTTP 200 docs links — search manually"}}</div>
        <div class="grid">
          <label>Auth (comma-sep e.g. oauth2,api_key)
            <input type="text" placeholder="oauth2 / api_key / basic / bearer_token / other" value="${{s.human_auth_methods || ""}}" oninput="updateField(${{a.id}}, 'human_auth_methods', this.value)" />
          </label>
          <label>Self-serve status
            ${{sel(a.id, "human_self_serve", ["free_self_serve","trial","paid_required","admin_approval","partner_gated","contact_sales","unknown"])}}
          </label>
          <label>API surface type
            ${{sel(a.id, "human_api_surface_type", ["rest","graphql","rest_and_graphql","rpc_or_sdk","cli_only","none","unknown"])}}
          </label>
          <label>Buildability
            ${{sel(a.id, "human_buildability", ["ready_now","ready_with_caveats","needs_outreach","not_feasible","unknown"])}}
          </label>
          <label>Error taxonomy (if agent missed)
            ${{sel(a.id, "human_error_type", ["none","stale_docs","ambiguous_docs","js_rendered","paywalled_docs","wrong_app","hallucination","wrong_auth_inference"])}}
          </label>
          <label>Notes
            <input type="text" value="${{s.human_notes || ""}}" oninput="updateField(${{a.id}}, 'human_notes', this.value)" />
          </label>
        </div>
      </div>`;
    }}).join("");
    save();
  </script>
</body>
</html>"""
