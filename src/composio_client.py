"""Composio SDK/API tool layer with documented fallback to public Composio catalog."""

from __future__ import annotations

import os
import re
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

from src.cache import DiskCache, utc_now_iso
from src.schema import ComposioCatalogCheck

load_dotenv()

COMPOSIO_SITEMAP_URL = "https://docs.composio.dev/sitemap.xml"
COMPOSIO_MANAGED_AUTH_URL = "https://docs.composio.dev/toolkits/managed-auth.md"
COMPOSIO_API_TOOLKITS_URL = "https://backend.composio.dev/api/v3.1/toolkits"

# Explicit slug overrides where app branding differs from Composio slug naming
APP_TO_COMPOSIO_CANDIDATES: dict[str, list[str]] = {
    "Salesforce": ["salesforce"],
    "HubSpot": ["hubspot"],
    "Pipedrive": ["pipedrive"],
    "Attio": ["attio"],
    "Twenty": ["twenty"],
    "Podio": ["podio"],
    "Zoho CRM": ["zoho", "zoho_crm", "zohocrm"],
    "Close": ["close", "closeio"],
    "Copper": ["copper"],
    "DealCloud": ["dealcloud"],
    "Zendesk": ["zendesk"],
    "Intercom": ["intercom"],
    "Freshdesk": ["freshdesk"],
    "Front": ["front"],
    "Pylon": ["pylon"],
    "LiveAgent": ["liveagent"],
    "Plain": ["plain"],
    "Help Scout": ["helpscout", "help_scout"],
    "Gorgias": ["gorgias"],
    "Gladly": ["gladly"],
    "Slack": ["slack", "slackbot"],
    "Twilio": ["twilio"],
    "Zoho Cliq": ["zoho_cliq", "zohocliq"],
    "Lark (Larksuite)": ["lark", "larksuite"],
    "Pumble": ["pumble"],
    "Discord": ["discord", "discordbot"],
    "Telegram": ["telegram"],
    "WhatsApp Business": ["whatsapp"],
    "Aircall": ["aircall"],
    "Vonage": ["vonage"],
    "Google Ads": ["googleads", "google_ads"],
    "Meta Ads": ["metaads", "meta_ads", "facebook_ads"],
    "LinkedIn Ads": ["linkedin_ads", "linkedin"],
    "GoHighLevel": ["gohighlevel", "highlevel"],
    "Mailchimp": ["mailchimp"],
    "Klaviyo": ["klaviyo"],
    "systeme.io": ["systeme", "systeme_io"],
    "Pinterest": ["pinterest"],
    "Threads (Meta)": ["threads"],
    "SendGrid": ["sendgrid"],
    "Shopify": ["shopify"],
    "WooCommerce": ["woocommerce"],
    "BigCommerce": ["bigcommerce"],
    "Salesforce Commerce Cloud": ["salesforce_commerce_cloud", "sfcc"],
    "Magento (Adobe Commerce)": ["magento", "adobe_commerce"],
    "Squarespace": ["squarespace"],
    "Ecwid": ["ecwid"],
    "Gumroad": ["gumroad"],
    "Amazon Selling Partner": ["amazon_sp", "amazon_selling_partner"],
    "fanbasis": ["fanbasis"],
    "DataForSEO": ["dataforseo"],
    "SE Ranking": ["seranking", "se_ranking"],
    "Ahrefs": ["ahrefs"],
    "MrScraper": ["mrscraper"],
    "Apify": ["apify"],
    "Firecrawl": ["firecrawl"],
    "Bright Data": ["brightdata", "bright_data"],
    "Sherlock": ["sherlock"],
    "Waterfall.io": ["waterfall"],
    "Clay": ["clay"],
    "GitHub": ["github"],
    "Vercel": ["vercel"],
    "Netlify": ["netlify"],
    "Cloudflare": ["cloudflare"],
    "Supabase": ["supabase"],
    "Neo4j": ["neo4j"],
    "Snowflake": ["snowflake"],
    "MongoDB Atlas": ["mongodb_atlas", "mongodb"],
    "Datadog": ["datadog"],
    "Sentry": ["sentry"],
    "Notion": ["notion"],
    "Airtable": ["airtable"],
    "Linear": ["linear"],
    "Jira": ["jira"],
    "Asana": ["asana"],
    "Monday.com": ["monday"],
    "ClickUp": ["clickup"],
    "Coda": ["coda"],
    "Smartsheet": ["smartsheet"],
    "Harvest": ["harvest"],
    "Stripe": ["stripe"],
    "Plaid": ["plaid"],
    "Binance": ["binance"],
    "Paygent Connect": ["paygent", "paygent_connect"],
    "iPayX": ["ipayx"],
    "QuickBooks": ["quickbooks"],
    "Xero": ["xero"],
    "Brex": ["brex"],
    "Ramp": ["ramp"],
    "PitchBook": ["pitchbook"],
    "NotebookLM": ["notebook_lm", "notebooklm"],
    "Otter AI": ["otter_ai", "otter"],
    "Fathom": ["fathom"],
    "Consensus": ["consensus"],
    "Reducto": ["reducto"],
    "Devin": ["devin"],
    "higgsfield": ["higgsfield"],
    "Mermaid CLI": ["mermaid", "mermaid_cli"],
    "YouTube Transcript": ["youtube_transcript", "youtube"],
    "Grain": ["grain"],
}


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


class ComposioCatalogClient:
    """Checks Composio's catalog via API v3.1 (if COMPOSIO_API_KEY) or public docs sitemap."""

    def __init__(self, cache: DiskCache, offline: bool = False) -> None:
        self.cache = cache
        self.offline = offline
        self.api_key = os.getenv("COMPOSIO_API_KEY", "").strip()
        self._slugs: dict[str, str] = {}
        self._source: str = COMPOSIO_SITEMAP_URL
        self._fetched_at: str = utc_now_iso()
        self.fallback_reason: Optional[str] = None

    async def load_catalog(self) -> dict[str, str]:
        if self._slugs:
            return self._slugs

        # 1. Try official Composio REST API v3.1 if COMPOSIO_API_KEY is present and online
        if self.api_key and not self.offline:
            try:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(
                        COMPOSIO_API_TOOLKITS_URL,
                        headers={"x-api-key": self.api_key},
                        params={"limit": 1000},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        items = data.get("items") or data.get("data") or []
                        for item in items:
                            slug = str(item.get("slug") or item.get("name") or "").lower()
                            if slug:
                                self._slugs[slug] = f"https://docs.composio.dev/toolkits/{slug}"
                        self._source = COMPOSIO_API_TOOLKITS_URL
                        self._fetched_at = utc_now_iso()
                        self.cache.put(
                            COMPOSIO_API_TOOLKITS_URL,
                            final_url=COMPOSIO_API_TOOLKITS_URL,
                            http_status=200,
                            headers=dict(resp.headers),
                            text=resp.text,
                            content_type="application/json",
                        )
                        return self._slugs
                    self.fallback_reason = f"Composio API returned HTTP {resp.status_code}; fell back to public docs sitemap."
            except Exception as exc:
                self.fallback_reason = f"Composio API request failed ({exc}); fell back to public docs sitemap."
        elif not self.api_key:
            self.fallback_reason = (
                "COMPOSIO_API_KEY not set in .env; fell back to Composio's public docs sitemap + managed-auth catalog."
            )

        # 2. Public fallback (also used in --offline mode from /cache)
        sitemap_rec = self.cache.get(COMPOSIO_SITEMAP_URL)
        managed_rec = self.cache.get(COMPOSIO_MANAGED_AUTH_URL)

        if not self.offline:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                if not sitemap_rec or sitemap_rec.get("http_status") != 200:
                    r1 = await client.get(
                        COMPOSIO_SITEMAP_URL,
                        headers={"User-Agent": "ToolkitReadinessIndex/1.0"},
                    )
                    sitemap_rec = self.cache.put(
                        COMPOSIO_SITEMAP_URL,
                        final_url=str(r1.url),
                        http_status=r1.status_code,
                        headers=dict(r1.headers),
                        text=r1.text,
                        content_type=r1.headers.get("content-type", ""),
                    )
                if not managed_rec or managed_rec.get("http_status") != 200:
                    r2 = await client.get(
                        COMPOSIO_MANAGED_AUTH_URL,
                        headers={"User-Agent": "ToolkitReadinessIndex/1.0"},
                    )
                    managed_rec = self.cache.put(
                        COMPOSIO_MANAGED_AUTH_URL,
                        final_url=str(r2.url),
                        http_status=r2.status_code,
                        headers=dict(r2.headers),
                        text=r2.text,
                        content_type=r2.headers.get("content-type", ""),
                    )

        if sitemap_rec and sitemap_rec.get("http_status") == 200:
            self._fetched_at = sitemap_rec["fetched_at"]
            for m in re.findall(r"https://docs\.composio\.dev/toolkits/([a-z0-9_-]+)", sitemap_rec["text"], re.I):
                slug = m.lower()
                if slug not in {"managed-auth", "meta-tools"}:
                    self._slugs[slug] = f"https://docs.composio.dev/toolkits/{slug}"
        if managed_rec and managed_rec.get("http_status") == 200:
            for m in re.findall(r"/toolkits/([a-z0-9_-]+)", managed_rec["text"], re.I):
                slug = m.lower()
                if slug not in {"managed-auth", "meta-tools"}:
                    self._slugs.setdefault(slug, f"https://docs.composio.dev/toolkits/{slug}")

        self._source = COMPOSIO_SITEMAP_URL
        return self._slugs

    def check_app(self, app_name: str) -> ComposioCatalogCheck:
        """Check whether app_name exists in Composio's catalog (exact slug match)."""
        candidates = list(APP_TO_COMPOSIO_CANDIDATES.get(app_name, []))
        base = _slugify(app_name)
        for extra in [base, base.replace("_", "")]:
            if extra and extra not in candidates:
                candidates.append(extra)

        for cand in candidates:
            if cand in self._slugs:
                return ComposioCatalogCheck(
                    exists=True,
                    slug=cand,
                    source=self._slugs[cand],
                    fetched_at=self._fetched_at,
                )
            # Also check <slug>_mcp variant if official MCP wrapper exists in Composio
            if f"{cand}_mcp" in self._slugs:
                return ComposioCatalogCheck(
                    exists=True,
                    slug=f"{cand}_mcp",
                    source=self._slugs[f"{cand}_mcp"],
                    fetched_at=self._fetched_at,
                )

        return ComposioCatalogCheck(
            exists=False,
            slug=None,
            source=self._source,
            fetched_at=self._fetched_at,
        )
