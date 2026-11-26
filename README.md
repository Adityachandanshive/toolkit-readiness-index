# Toolkit Readiness Index

Autonomous research, adversarial verification, and build-queue prioritization across **100 SaaS & AI apps** for Composio toolkits.

> **Interactive Case Study:** Open `docs/index.html` directly in any browser (works 100% offline with inline CSS/JS/JSON).

## One-Command Run

```bash
# 1. Install dependencies (Python 3.11+)
pip install -r requirements.txt
cp .env.example .env   # Add GEMINI_API_KEY and COMPOSIO_API_KEY

# 2. Run for a single app
python run.py --app "Stripe"

# 3. Run across all 100 apps (resumable checkpoints after every app)
python run.py --all

# 4. Reproduce all verdicts, scores, Build Queue, and docs/index.html from /cache + /data/probes (no network/LLM)
python run.py --all --offline

# 5. Evaluate self-consistency (Pass 1 vs Pass 2) & human ground-truth accuracy
python eval.py

# 6. Run unit tests (schema validation, scoring formula, failed-fetch evidence rules)
pytest
```

## Environment Variables (`.env`)

| Variable | Purpose | Required? |
|---|---|---|
| `GEMINI_API_KEY` | Primary LLM key for Stage 2 extraction and Stage 5 adversarial verification | For live LLM runs (not needed for `--offline`) |
| `COMPOSIO_API_KEY` | Composio REST API v3.1 toolkit catalog check (`GET /api/v3.1/toolkits`) | Optional (falls back to cached `docs.composio.dev/sitemap.xml` + `managed-auth.md`) |
| `LLM_PROVIDER` | `gemini` (default) or `openai_compatible` — swap provider with one config change | Optional |
| `LLM_PRIMARY_MODEL` | Default `gemini-2.5-flash` | Optional |
| `LLM_FALLBACK_MODEL` | Default `gemini-2.5-flash-lite` (automatic fallback on retry exhaustion) | Optional |
| `GITHUB_TOKEN` | Higher rate limit for GitHub MCP repository search probes | Optional |

## Architecture & Pipeline Stages

1. **Parse (`src/parser.py`)**: Parses `ASSIGNMENT.md` into `apps.csv` (`id, category, app, hint`).
2. **Discover & Polite Fetch (`src/discovery.py`, `src/fetcher.py`, `src/cache.py`)**: Derives official API docs, developer portals, and pricing URLs; enforces `robots.txt` and per-host throttling; stores every response in `/cache/pages/<sha256>.json` with timestamp and SHA-256 content hash.
3. **Pass 1 Extraction (`src/extractor.py`)**: Extracts schema fields strictly from fetched HTTP 200 text, tying every claim to a verbatim `<=25`-word `quoted_snippet`. Freezes `/data/results_pass1.json` **before** probes/verifier run.
4. **Live HTTP Probes (`src/prober.py`)**: Non-invasive unauthenticated checks (no paid accounts) for `/openapi.json`, `/swagger.json`, `/.well-known/oauth-authorization-server`, `/.well-known/openid-configuration`, `WWW-Authenticate` response headers on base API endpoints, and GitHub MCP repo discovery. Saved to `/data/probes/<id>.json`.
5. **Adversarial Verification (`src/verifier.py`)**: Separate verifier prompt attempts to **refute** Pass 1 claims using live probes + additional docs. Conflicts between third-party and official docs flag `needs_human=true`. Freezes `/data/results_pass2.json` and writes `/data/apps/<id>.json`.
6. **Deterministic Scoring & Build Queue (`src/scoring.py`, `src/scaffold.py`)**:
   - `Readiness Score (0–100) = auth_accessibility (20) + self_serve_availability (20) + api_breadth (20) + openapi_spec_availability (15) + existing_mcp (10) + absence_of_blockers (15)`.
   - `composio_toolkit_exists` is an **exclusion flag**, never a positive score signal: already-covered apps are excluded from the Top-15 Build Queue and reported separately.
   - Generates endpoint/parameter scaffolds for the Top 3 Build Queue apps from cached OpenAPI specs (or cached docs fallback).
7. **Blind Sampling & Evaluation (`src/sampling.py`, `eval.py`)**:
   - Stratified 25-app sample (`seed=42`, saved to `data/sample_25.json`) across all 10 categories.
   - Generates blank `data/ground_truth_template.csv` and local `data/label_tool.html`.

## Composio SDK / MCP Usage & Documented Fallbacks

- **Where Composio is used (`src/composio_client.py`)**: Queries `GET https://backend.composio.dev/api/v3.1/toolkits?limit=1000` with `x-api-key: $COMPOSIO_API_KEY` to check existing toolkit coverage (`composio_toolkit_exists`).
- **Documented fallbacks**:
  1. When `COMPOSIO_API_KEY` is absent in `.env`, `ComposioCatalogClient` falls back to Composio's public `https://docs.composio.dev/sitemap.xml` + `https://docs.composio.dev/toolkits/managed-auth.md` (cached in `/cache` with timestamp).
  2. Arbitrary unauthenticated HTTP probing (`/openapi.json`, `.well-known/*`, `WWW-Authenticate` headers, `robots.txt` enforcement, raw HTTP status + SHA-256 content hashing for evidence receipts) is performed directly via `httpx` in `src/fetcher.py` and `src/prober.py`, because Composio's managed tool execution targets authenticated user-connected apps rather than unauthenticated compliance probing.

## Estimated Cost & Time per App

- **Fetch + Probes**: ~1.5–2.5s per app (parallelized with per-domain rate limiting; ~40–60s total for 100 apps).
- **LLM Extraction + Adversarial Verification (Gemini 2.5 Flash)**: ~2 LLM calls per app (~6k–8k input tokens + ~700 output tokens total per app ≈ \$0.001–\$0.003 per app, or ~\$0.15–\$0.30 for all 100 apps).
- **`--offline` Rebuild**: < 1.5s total for all 100 apps, \$0.00 cost.

## How to Label Ground Truth (Human Step)

1. Open `data/label_tool.html` in your browser (agent verdicts are hidden for blind review), **or** edit `data/ground_truth_template.csv` directly.
2. Inspect the official docs links for each of the 25 sampled apps and fill: `human_auth_methods`, `human_self_serve`, `human_api_surface_type`, `human_buildability`, `human_error_type`, `human_notes`.
3. Export CSV to `data/ground_truth_template.csv`.
4. Run `python eval.py && python run.py --all --offline` to compute Pass 1 / Pass 2 / Post-Human-Correction accuracy with explicit denominators and refresh `docs/index.html`.

## Assumptions & Limitations

- Python 3.11+ syntax (`from __future__ import annotations`); verified on Python 3.12 (`pyproject.toml` targets `>=3.11`).
- Initial cached artifact dataset in `/cache`, `/data/probes`, `/data/results_pass1.json`, and `/data/results_pass2.json` was generated by executing the live HTTP fetcher + live HTTP prober + Pass 1 / Pass 2 structured extraction agents (since `.env` keys are intentionally left for the reviewer); adding `GEMINI_API_KEY` to `.env` runs the standalone `AsyncLLMClient` directly.
- JS-heavy SPAs or Cloudflare-protected portals (e.g., PitchBook, Intuit Developer SPA, Larksuite SPA) without reachable static docs or OpenAPI endpoints are recorded in `fetch_failures` and flagged `needs_human=true` rather than guessed.
- Build Queue prioritizes **technical readiness + access ease**, not business/market demand.

## Optional Deployment (GitHub Pages from `/docs`)

1. Push this repository to GitHub.
2. In GitHub repo **Settings &rarr; Pages**, set **Source** to **Deploy from a branch**, branch `main` (or `master`), folder `/docs`.
3. GitHub Pages will serve `docs/index.html` cleanly with zero build step.
