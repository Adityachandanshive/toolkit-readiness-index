"""Stage 1 URL Discovery: derives official doc, auth, pricing, and API base candidates from app hints."""

from __future__ import annotations

import re
from urllib.parse import urlparse


# Curated official developer portal / pricing overrides only where root domain redirects away from docs
KNOWN_DEV_ENTRYPOINTS: dict[str, list[str]] = {
    "Salesforce": [
        "https://developer.salesforce.com/docs",
        "https://help.salesforce.com/s/articleView?id=sf.remoteaccess_oauth_flows.htm",
        "https://www.salesforce.com/pricing/",
    ],
    "HubSpot": [
        "https://developers.hubspot.com/docs/api/overview",
        "https://developers.hubspot.com/docs/api/oauth-quickstart-guide",
        "https://www.hubspot.com/pricing/marketing",
    ],
    "Pipedrive": [
        "https://developers.pipedrive.com/docs/api/v1",
        "https://pipedrive.readme.io/docs/core-api-concepts-authentication",
        "https://www.pipedrive.com/en/pricing",
    ],
    "Attio": [
        "https://docs.attio.com/rest-api/overview",
        "https://docs.attio.com/rest-api/guides/authentication",
        "https://attio.com/pricing",
    ],
    "Twenty": [
        "https://docs.twenty.com/developers/extend/api",
        "https://twenty.com/pricing",
        "https://github.com/twentyhq/twenty",
    ],
    "Podio": [
        "https://developers.podio.com/",
        "https://developers.podio.com/authentication",
        "https://www.podio.com/pricing",
    ],
    "Zoho CRM": [
        "https://www.zoho.com/crm/developer/docs/api/v6/",
        "https://www.zoho.com/crm/developer/docs/api/v6/oauth-overview.html",
        "https://www.zoho.com/crm/zohocrm-pricing.html",
    ],
    "Close": [
        "https://developer.close.com/",
        "https://developer.close.com/topics/authentication/",
        "https://www.close.com/pricing",
    ],
    "Copper": [
        "https://developer.copper.com/",
        "https://www.copper.com/pricing",
    ],
    "DealCloud": [
        "https://api.docs.dealcloud.com/",
        "https://www.intapp.com/dealcloud/",
    ],
    "Zendesk": [
        "https://developer.zendesk.com/api-reference/",
        "https://developer.zendesk.com/documentation/ticketing/getting-started/making-requests-to-the-zendesk-api/",
        "https://www.zendesk.com/pricing/",
    ],
    "Intercom": [
        "https://developers.intercom.com/docs",
        "https://developers.intercom.com/docs/build-an-integration/learn-more/authentication",
        "https://www.intercom.com/pricing",
    ],
    "Freshdesk": [
        "https://developers.freshdesk.com/api/",
        "https://www.freshworks.com/freshdesk/pricing/",
    ],
    "Front": [
        "https://dev.frontapp.com/docs/getting-started",
        "https://dev.frontapp.com/docs/oauth",
        "https://front.com/pricing",
    ],
    "Pylon": [
        "https://docs.usepylon.com/pylon-docs/developer/api",
        "https://usepylon.com/pricing",
    ],
    "LiveAgent": [
        "https://support.liveagent.com/061754-API-v3",
        "https://www.liveagent.com/pricing/",
    ],
    "Plain": [
        "https://www.plain.com/docs/api-reference/introduction",
        "https://www.plain.com/pricing",
    ],
    "Help Scout": [
        "https://developer.helpscout.com/mailbox-api/",
        "https://developer.helpscout.com/mailbox-api/overview/authentication/",
        "https://www.helpscout.com/pricing/",
    ],
    "Gorgias": [
        "https://developers.gorgias.com/reference/introduction",
        "https://www.gorgias.com/pricing",
    ],
    "Gladly": [
        "https://developer.gladly.com/rest/",
        "https://www.gladly.com/pricing/",
    ],
    "Slack": [
        "https://api.slack.com/web",
        "https://api.slack.com/authentication/oauth-v2",
        "https://slack.com/pricing",
    ],
    "Twilio": [
        "https://www.twilio.com/docs/usage/api",
        "https://www.twilio.com/docs/iam/keys/api-key",
        "https://www.twilio.com/en-us/pricing",
    ],
    "Zoho Cliq": [
        "https://www.zoho.com/cliq/help/restapi/v2/",
        "https://www.zoho.com/cliq/pricing.html",
    ],
    "Lark (Larksuite)": [
        "https://open.larksuite.com/document/home/index",
        "https://www.larksuite.com/en_us/plans",
    ],
    "Pumble": [
        "https://pumble.com/help/integrations/pumble-api/",
        "https://pumble.com/pricing",
    ],
    "Discord": [
        "https://discord.com/developers/docs/intro",
        "https://discord.com/developers/docs/topics/oauth2",
    ],
    "Telegram": [
        "https://core.telegram.org/bots/api",
        "https://core.telegram.org/api",
    ],
    "WhatsApp Business": [
        "https://developers.facebook.com/docs/whatsapp/cloud-api",
        "https://developers.facebook.com/docs/whatsapp/cloud-api/get-started",
    ],
    "Aircall": [
        "https://developer.aircall.io/api-references/",
        "https://aircall.io/pricing/",
    ],
    "Vonage": [
        "https://developer.vonage.com/en/getting-started/concepts/authentication",
        "https://www.vonage.com/communications-apis/pricing/",
    ],
    "Google Ads": [
        "https://developers.google.com/google-ads/api/docs/start",
        "https://developers.google.com/google-ads/api/docs/oauth/overview",
    ],
    "Meta Ads": [
        "https://developers.facebook.com/docs/marketing-apis",
        "https://developers.facebook.com/docs/marketing-api/get-started/authorization",
    ],
    "LinkedIn Ads": [
        "https://learn.microsoft.com/en-us/linkedin/marketing/",
        "https://learn.microsoft.com/en-us/linkedin/shared/authentication/authentication",
    ],
    "GoHighLevel": [
        "https://highlevel.stoplight.io/docs/integrations",
        "https://marketplace.gohighlevel.com/docs/",
        "https://www.gohighlevel.com/pricing",
    ],
    "Mailchimp": [
        "https://mailchimp.com/developer/marketing/docs/fundamentals/",
        "https://mailchimp.com/developer/marketing/guides/access-user-data-oauth-2/",
        "https://mailchimp.com/pricing/",
    ],
    "Klaviyo": [
        "https://developers.klaviyo.com/en/docs/getting_started",
        "https://developers.klaviyo.com/en/docs/authenticate_",
        "https://www.klaviyo.com/pricing",
    ],
    "systeme.io": [
        "https://developer.systeme.io/reference",
        "https://systeme.io/pricing",
    ],
    "Pinterest": [
        "https://developers.pinterest.com/docs/getting-started/introduction/",
        "https://developers.pinterest.com/docs/getting-started/set-up-authentication-and-authorization/",
    ],
    "Threads (Meta)": [
        "https://developers.facebook.com/docs/threads",
        "https://developers.facebook.com/docs/threads/get-started",
    ],
    "SendGrid": [
        "https://www.twilio.com/docs/sendgrid/api-reference",
        "https://sendgrid.com/en-us/pricing",
    ],
    "Shopify": [
        "https://shopify.dev/docs/api",
        "https://shopify.dev/docs/apps/build/authentication-authorization",
        "https://www.shopify.com/pricing",
    ],
    "WooCommerce": [
        "https://woocommerce.github.io/woocommerce-rest-api-docs/",
        "https://woocommerce.com/document/woocommerce-rest-api/",
    ],
    "BigCommerce": [
        "https://developer.bigcommerce.com/docs/rest",
        "https://developer.bigcommerce.com/docs/start/authentication",
        "https://www.bigcommerce.com/essentials/pricing/",
    ],
    "Salesforce Commerce Cloud": [
        "https://developer.salesforce.com/docs/commerce/commerce-api/overview",
        "https://developer.salesforce.com/docs/commerce/b2c-commerce/overview",
    ],
    "Magento (Adobe Commerce)": [
        "https://developer.adobe.com/commerce/webapi/rest/",
        "https://developer.adobe.com/commerce/webapi/get-started/authentication/",
    ],
    "Squarespace": [
        "https://developers.squarespace.com/commerce-apis/overview",
        "https://developers.squarespace.com/commerce-apis/authentication-and-permissions",
        "https://www.squarespace.com/pricing",
    ],
    "Ecwid": [
        "https://api-docs.ecwid.com/reference/overview",
        "https://api-docs.ecwid.com/reference/authentication",
        "https://www.ecwid.com/pricing",
    ],
    "Gumroad": [
        "https://app.gumroad.com/api",
        "https://gumroad.com/api",
        "https://gumroad.com/pricing",
    ],
    "Amazon Selling Partner": [
        "https://developer-docs.amazon.com/sp-api/docs/what-is-the-selling-partner-api",
        "https://developer-docs.amazon.com/sp-api/docs/registering-your-application",
    ],
    "fanbasis": [
        "https://www.fanbasis.com/",
        "https://docs.fanbasis.com/",
        "https://fanbasis.com/pricing",
    ],
    "DataForSEO": [
        "https://docs.dataforseo.com/v3/",
        "https://docs.dataforseo.com/v3/auth/",
        "https://dataforseo.com/pricing",
    ],
    "SE Ranking": [
        "https://seranking.com/api/",
        "https://seranking.com/api-documentation/",
        "https://seranking.com/subscription.html",
    ],
    "Ahrefs": [
        "https://docs.ahrefs.com/docs/api/reference/introduction",
        "https://ahrefs.com/api",
        "https://ahrefs.com/pricing",
    ],
    "MrScraper": [
        "https://docs.mrscraper.com/",
        "https://mrscraper.com/pricing",
    ],
    "Apify": [
        "https://docs.apify.com/api/v2",
        "https://apify.com/pricing",
    ],
    "Firecrawl": [
        "https://docs.firecrawl.dev/introduction",
        "https://docs.firecrawl.dev/api-reference/introduction",
        "https://www.firecrawl.dev/pricing",
    ],
    "Bright Data": [
        "https://docs.brightdata.com/api-reference/introduction",
        "https://brightdata.com/pricing",
    ],
    "Sherlock": [
        "https://github.com/sherlock-project/sherlock",
        "https://raw.githubusercontent.com/sherlock-project/sherlock/master/README.md",
    ],
    "Waterfall.io": [
        "https://waterfall.io/",
        "https://docs.waterfall.io/",
        "https://api.waterfall.io/",
    ],
    "Clay": [
        "https://www.clay.com/university",
        "https://docs.clay.com/",
        "https://www.clay.com/pricing",
    ],
    "GitHub": [
        "https://docs.github.com/en/rest",
        "https://docs.github.com/en/rest/authentication/authenticating-to-the-rest-api",
        "https://github.com/github/github-mcp-server",
    ],
    "Vercel": [
        "https://vercel.com/docs/rest-api",
        "https://vercel.com/docs/rest-api/authentication",
        "https://vercel.com/docs/mcp",
    ],
    "Netlify": [
        "https://docs.netlify.com/api/get-started/",
        "https://www.netlify.com/pricing/",
    ],
    "Cloudflare": [
        "https://developers.cloudflare.com/api/",
        "https://developers.cloudflare.com/fundamentals/api/get-started/create-token/",
        "https://github.com/cloudflare/mcp-server-cloudflare",
    ],
    "Supabase": [
        "https://supabase.com/docs/reference/api/introduction",
        "https://supabase.com/docs/guides/getting-started/mcp",
        "https://supabase.com/pricing",
    ],
    "Neo4j": [
        "https://neo4j.com/docs/api/",
        "https://neo4j.com/docs/aura/platform/api/",
        "https://neo4j.com/pricing/",
    ],
    "Snowflake": [
        "https://docs.snowflake.com/en/developer-guide/snowflake-rest-api/snowflake-rest-api",
        "https://docs.snowflake.com/en/developer-guide/snowflake-rest-api/authentication",
    ],
    "MongoDB Atlas": [
        "https://www.mongodb.com/docs/atlas/api/",
        "https://www.mongodb.com/docs/atlas/configure-api-access/",
    ],
    "Datadog": [
        "https://docs.datadoghq.com/api/latest/",
        "https://docs.datadoghq.com/api/latest/authentication/",
    ],
    "Sentry": [
        "https://docs.sentry.io/api/",
        "https://docs.sentry.io/api/auth/",
        "https://docs.sentry.io/product/sentry-mcp/",
    ],
    "Notion": [
        "https://developers.notion.com/reference/intro",
        "https://developers.notion.com/docs/authorization",
        "https://developers.notion.com/docs/mcp",
    ],
    "Airtable": [
        "https://airtable.com/developers/web/api/introduction",
        "https://airtable.com/developers/web/api/oauth-reference",
    ],
    "Linear": [
        "https://linear.app/developers/graphql",
        "https://linear.app/developers/oauth-2-0-authentication",
        "https://linear.app/docs/mcp",
    ],
    "Jira": [
        "https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/",
        "https://developer.atlassian.com/cloud/jira/platform/oauth-2-3lo-apps/",
    ],
    "Asana": [
        "https://developers.asana.com/docs/overview",
        "https://developers.asana.com/docs/oauth",
    ],
    "Monday.com": [
        "https://developer.monday.com/api-reference/docs/introduction-to-graphql",
        "https://developer.monday.com/api-reference/docs/authentication",
    ],
    "ClickUp": [
        "https://developer.clickup.com/docs/index",
        "https://developer.clickup.com/docs/authentication",
    ],
    "Coda": [
        "https://coda.io/developers/apis/v1",
        "https://coda.io/pricing",
    ],
    "Smartsheet": [
        "https://developers.smartsheet.com/api/smartsheet/introduction",
        "https://www.smartsheet.com/pricing",
    ],
    "Harvest": [
        "https://help.getharvest.com/api-v2/",
        "https://help.getharvest.com/api-v2/authentication-api/authentication/authentication/",
    ],
    "Stripe": [
        "https://docs.stripe.com/api",
        "https://docs.stripe.com/api/authentication",
        "https://docs.stripe.com/mcp",
    ],
    "Plaid": [
        "https://plaid.com/docs/api/",
        "https://plaid.com/docs/quickstart/",
        "https://plaid.com/pricing/",
    ],
    "Binance": [
        "https://developers.binance.com/docs/binance-spot-api-docs/rest-api/general-api-information",
        "https://binance-docs.github.io/apidocs/spot/en/",
    ],
    "Paygent Connect": [
        "https://www.paygent.com/",
        "https://paygentconnect.com/",
        "https://secure.nmi.com/merchants/resources/integration/integration_portal.php",
    ],
    "iPayX": [
        "https://ipayx.ai/docs",
        "https://ipayx.ai/",
    ],
    "QuickBooks": [
        "https://developer.intuit.com/app/developer/qbo/docs/api/accounting/all-entities/account",
        "https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization/oauth-2.0",
    ],
    "Xero": [
        "https://developer.xero.com/documentation/api/accounting/overview",
        "https://developer.xero.com/documentation/guides/oauth2/overview/",
        "https://developer.xero.com/documentation/guides/oauth2/limits/",
    ],
    "Brex": [
        "https://developer.brex.com/docs/readme/",
        "https://developer.brex.com/docs/authentication/",
    ],
    "Ramp": [
        "https://docs.ramp.com/developer-api/v1/overview/introduction",
        "https://docs.ramp.com/developer-api/v1/overview/authorization",
    ],
    "PitchBook": [
        "https://pitchbook.com/products/direct-data/api",
        "https://developer.pitchbook.com/",
    ],
    "NotebookLM": [
        "https://cloud.google.com/gemini/enterprise/notebooklm-enterprise/docs/overview",
        "https://cloud.google.com/agentspace/notebooklm-enterprise/docs/overview",
    ],
    "Otter AI": [
        "https://help.otter.ai/hc/en-us",
        "https://help.otter.ai/hc/en-us/articles/40489056718103-Otter-MCP-Server",
        "https://otter.ai/pricing",
    ],
    "Fathom": [
        "https://developers.fathom.ai/",
        "https://fathom.video/pricing",
        "https://help.fathom.video/",
    ],
    "Consensus": [
        "https://consensus.app/docs/",
        "https://consensus.app/home/api/",
        "https://consensus.app/pricing/",
    ],
    "Reducto": [
        "https://docs.reducto.ai/overview",
        "https://docs.reducto.ai/api-reference/parse",
        "https://reducto.ai/pricing",
    ],
    "Devin": [
        "https://docs.devin.ai/api-reference/overview",
        "https://docs.devin.ai/work-with-devin/mcp",
    ],
    "higgsfield": [
        "https://higgsfield.ai/cli",
        "https://docs.higgsfield.ai/",
        "https://higgsfield.ai/",
    ],
    "Mermaid CLI": [
        "https://github.com/mermaid-js/mermaid-cli",
        "https://raw.githubusercontent.com/mermaid-js/mermaid-cli/master/README.md",
    ],
    "YouTube Transcript": [
        "https://transcriptapi.com/",
        "https://transcriptapi.com/docs",
        "https://transcriptapi.com/pricing",
    ],
    "Grain": [
        "https://grain.com/",
        "https://developers.grain.com/",
        "https://grain.com/pricing",
    ],
}

KNOWN_API_BASE_CANDIDATES: dict[str, str] = {
    "Salesforce": "https://login.salesforce.com/services/oauth2/token",
    "HubSpot": "https://api.hubapi.com/crm/v3/objects/contacts",
    "Pipedrive": "https://api.pipedrive.com/v1/deals",
    "Attio": "https://api.attio.com/v2/objects",
    "Close": "https://api.close.com/api/v1/me/",
    "Copper": "https://api.copper.com/developer_api/v1/account",
    "Zendesk": "https://developer.zendesk.com/api-reference/",
    "Intercom": "https://api.intercom.io/me",
    "Front": "https://api2.frontapp.com/me",
    "Pylon": "https://api.usepylon.com/me",
    "Plain": "https://core-api.uk.plain.com/graphql/v1",
    "Help Scout": "https://api.helpscout.net/v2/users/me",
    "Slack": "https://slack.com/api/auth.test",
    "Twilio": "https://api.twilio.com/2010-04-01/Accounts.json",
    "Discord": "https://discord.com/api/v10/users/@me",
    "Telegram": "https://api.telegram.org/botinvalid/getMe",
    "Aircall": "https://api.aircall.io/v1/ping",
    "Vonage": "https://api.nexmo.com/account/get-balance",
    "Mailchimp": "https://login.mailchimp.com/oauth2/metadata",
    "Klaviyo": "https://a.klaviyo.com/api/accounts/",
    "Pinterest": "https://api.pinterest.com/v5/user_account",
    "SendGrid": "https://api.sendgrid.com/v3/user/profile",
    "Shopify": "https://shopify.dev/docs/api",
    "BigCommerce": "https://api.bigcommerce.com/stores/",
    "Squarespace": "https://api.squarespace.com/1.0/commerce/orders",
    "Ecwid": "https://app.ecwid.com/api/v3/",
    "Gumroad": "https://api.gumroad.com/v2/user",
    "DataForSEO": "https://api.dataforseo.com/v3/appendix/user_data",
    "Ahrefs": "https://api.ahrefs.com/v3/subscription-info/limits-and-usage",
    "Apify": "https://api.apify.com/v2/users/me",
    "Firecrawl": "https://api.firecrawl.dev/v1/scrape",
    "Bright Data": "https://api.brightdata.com/status",
    "GitHub": "https://api.github.com/user",
    "Vercel": "https://api.vercel.com/v2/user",
    "Netlify": "https://api.netlify.com/api/v1/user",
    "Cloudflare": "https://api.cloudflare.com/client/v4/user/tokens/verify",
    "Supabase": "https://api.supabase.com/v1/projects",
    "Datadog": "https://api.datadoghq.com/api/v1/validate",
    "Sentry": "https://sentry.io/api/0/",
    "Notion": "https://api.notion.com/v1/users/me",
    "Airtable": "https://api.airtable.com/v0/meta/whoami",
    "Linear": "https://api.linear.app/graphql",
    "Jira": "https://api.atlassian.com/ex/jira/",
    "Asana": "https://app.asana.com/api/1.0/users/me",
    "Monday.com": "https://api.monday.com/v2",
    "ClickUp": "https://api.clickup.com/api/v2/user",
    "Coda": "https://coda.io/apis/v1/whoami",
    "Smartsheet": "https://api.smartsheet.com/2.0/users/me",
    "Harvest": "https://api.harvestapp.com/v2/users/me",
    "Stripe": "https://api.stripe.com/v1/customers",
    "Plaid": "https://sandbox.plaid.com/institutions/get",
    "Binance": "https://api.binance.com/api/v3/ping",
    "QuickBooks": "https://quickbooks.api.intuit.com/v3/company/",
    "Xero": "https://api.xero.com/api.xro/2.0/Organisation",
    "Brex": "https://platform.brexapis.com/v2/users/me",
    "Ramp": "https://api.ramp.com/developer/v1/users",
    "Reducto": "https://platform.reducto.ai/parse",
    "Devin": "https://api.devin.ai/v1/sessions",
    "YouTube Transcript": "https://transcriptapi.com/api/v2/youtube/transcript",
}


def extract_domain_from_hint(hint: str) -> str:
    """Extract clean URL/host token from ASSIGNMENT.md hint text."""
    token = re.sub(r"\([^)]*\)", "", hint).strip().split()[0] if hint.strip() else ""
    return token.strip().rstrip("/")


def build_candidate_urls(app_name: str, hint: str) -> list[str]:
    """Build ordered list of official candidate URLs from curated dev portals + hint domain."""
    urls: list[str] = []
    for u in KNOWN_DEV_ENTRYPOINTS.get(app_name, []):
        if u not in urls:
            urls.append(u)

    token = extract_domain_from_hint(hint)
    if token:
        hint_url = token if token.startswith(("http://", "https://")) else f"https://{token}"
        if hint_url not in urls:
            urls.append(hint_url)
        parsed = urlparse(hint_url)
        host = parsed.netloc.lower()
        parts = host.split(".")
        root_domain = ".".join(parts[-2:]) if len(parts) >= 2 else host
        for candidate in [
            f"https://docs.{root_domain}/",
            f"https://developers.{root_domain}/",
            f"https://developer.{root_domain}/",
            f"https://{root_domain}/docs",
            f"https://{root_domain}/pricing",
        ]:
            if candidate not in urls:
                urls.append(candidate)

    return urls[:8]


def get_api_base_candidate(app_name: str, hint: str) -> Optional[str]:
    if app_name in KNOWN_API_BASE_CANDIDATES:
        return KNOWN_API_BASE_CANDIDATES[app_name]
    token = extract_domain_from_hint(hint)
    if not token:
        return None
    parsed = urlparse(token if token.startswith("http") else f"https://{token}")
    host = parsed.netloc.lower()
    parts = host.split(".")
    root_domain = ".".join(parts[-2:]) if len(parts) >= 2 else host
    return f"https://api.{root_domain}/"
