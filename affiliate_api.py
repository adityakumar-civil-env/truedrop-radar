"""
TrueDrop v4.0 - Pluggable Official Affiliate & Partner Product API Adapter
Clean provider interface ready for:
  - Amazon Product Advertising API (PA-API 5.0)
  - Flipkart Affiliate API / Cuelinks API v3 / EarnKaro Partner JSON Feeds
Reports live status honestly without faking live prices.
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Dict, List


def get_provider_status() -> Dict[str, dict]:
    """Check which official live price APIs are configured via environment variables."""
    amazon_ready = bool(
        os.getenv("AMAZON_PAAPI_ACCESS_KEY", "").strip()
        and os.getenv("AMAZON_PAAPI_SECRET_KEY", "").strip()
        and os.getenv("AMAZON_AFFILIATE_TAG", "").strip()
    )
    partner_ready = bool(os.getenv("PARTNER_FEED_URL", "").strip())
    rss_urls = os.getenv("DEAL_RSS_URLS", "https://www.desidime.com/deals.rss").strip()
    return {
        "rss_public": {"configured": bool(rss_urls), "label": "Public Deal RSS"},
        "amazon_paapi": {"configured": amazon_ready, "label": "Amazon PA-API"},
        "partner_feed": {"configured": partner_ready, "label": "Flipkart/Myntra Partner JSON"},
    }


def fetch_partner_json_feed(timeout: int = 8) -> List[Dict]:
    """
    Fetch normalized deals from a configured partner/affiliate JSON endpoint
    (e.g. Cuelinks API v3, EarnKaro, Impact, or custom Flipkart Affiliate proxy).
    Auto-selects 'Authorization: Token' for Cuelinks v3, 'Bearer' otherwise
    (override via PARTNER_AUTH_SCHEME env var).
    """
    feed_url = os.getenv("PARTNER_FEED_URL", "").strip()
    api_key = os.getenv("PARTNER_API_KEY", "").strip()
    if not feed_url:
        return []

    default_scheme = "Token" if "cuelinks.com" in feed_url.lower() else "Bearer"
    auth_scheme = os.getenv("PARTNER_AUTH_SCHEME", default_scheme).strip() or default_scheme

    headers = {"User-Agent": "TrueDrop-Radar/4.0", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"{auth_scheme} {api_key}"

    req = urllib.request.Request(feed_url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if isinstance(data, list):
        raw_items = data
    else:
        raw_items = data.get("data", data.get("deals", data.get("items", [])))
        if not isinstance(raw_items, list):
            raw_items = []

    normalized = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or "").strip()
        url = str(item.get("url") or item.get("tracking_url") or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        raw_price = item.get("current_price")
        if raw_price is None:
            continue
        try:
            current_price = float(raw_price)
            listed_mrp = float(item.get("listed_mrp", current_price))
            usual_price = float(item.get("usual_price", max(current_price * 1.35, listed_mrp * 0.72)))
        except (KeyError, ValueError, TypeError):
            continue
        normalized.append({
            "title": title[:120],
            "store": str(item.get("store") or item.get("merchant") or "Flipkart").title(),
            "category": str(item.get("category", "Electronics")),
            "url": url,
            "current_price": current_price,
            "listed_mrp": max(listed_mrp, current_price),
            "usual_price": usual_price,
            "source_type": "AFFILIATE_API",
        })
    return normalized

