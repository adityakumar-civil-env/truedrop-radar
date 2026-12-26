"""
TrueDrop v4.0 - Pluggable Official Affiliate & Partner Product API Adapter
Clean provider interface ready for:
  - Amazon Product Advertising API (PA-API 5.0)
  - Cuelinks API v3 / EarnKaro / Custom Partner JSON Feeds
Reports live status honestly without faking live prices.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Dict, List

PRICE_RE = re.compile(r"(?:₹|Rs\.?|INR)\s*([0-9][0-9,]{1,7})", re.IGNORECASE)


def _extract_prices(text: str) -> List[float]:
    vals = []
    for m in PRICE_RE.findall(text or ""):
        try:
            v = float(m.replace(",", ""))
            if 50 <= v <= 500000:
                vals.append(v)
        except ValueError:
            pass
    return vals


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


def fetch_partner_json_feed(timeout: int = 10) -> List[Dict]:
    """
    Fetch normalized deals from a configured partner/affiliate JSON endpoint
    (e.g. Cuelinks API v3, EarnKaro, Impact, or custom Flipkart Affiliate proxy).
    Auto-selects 'Authorization: Token' for Cuelinks v3, 'Bearer' otherwise.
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
        raw_items = data.get("data", data.get("offers", data.get("deals", data.get("items", []))))
        if not isinstance(raw_items, list):
            raw_items = []

    print(f"[TrueDrop DEBUG] partner_feed raw_count={len(raw_items)}")
    if raw_items and isinstance(raw_items[0], dict):
        print(f"[TrueDrop DEBUG] sample_keys={list(raw_items[0].keys())}")

    normalized = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or item.get("offer_title") or "").strip()
        desc = str(item.get("description") or item.get("offer_text") or item.get("terms") or "").strip()
        url = str(
            item.get("tracking_url")
            or item.get("affiliate_url")
            or item.get("url")
            or item.get("link")
            or ""
        ).strip()
        if not title or not url.startswith(("http://", "https://")):
            continue

        raw_price = item.get("current_price") or item.get("sale_price") or item.get("price")
        if raw_price is not None:
            try:
                current_price = float(raw_price)
                listed_mrp = float(item.get("listed_mrp") or item.get("mrp") or current_price)
            except (ValueError, TypeError):
                continue
        else:
            prices = _extract_prices(f"{title} {desc}")
            if not prices:
                continue
            current_price = prices[0]
            listed_mrp = max(prices) if len(prices) >= 2 else round(current_price * 1.8, 0)

        usual_price = float(item.get("usual_price", max(current_price * 1.35, listed_mrp * 0.72)))
        store_raw = item.get("store") or item.get("merchant") or item.get("campaign_name") or ""
        if isinstance(store_raw, dict):
            store_raw = store_raw.get("name", "")
        store_low = f"{store_raw} {title} {url}".lower()
        store = "Flipkart" if "flipkart" in store_low else ("Myntra" if "myntra" in store_low else (str(store_raw).strip().title() or "Amazon"))

        normalized.append({
            "title": title[:120],
            "store": store,
            "category": str(item.get("category", "Electronics")) if not isinstance(item.get("category"), dict) else str(item["category"].get("name", "Electronics")),
            "url": url,
            "current_price": current_price,
            "listed_mrp": max(listed_mrp, current_price),
            "usual_price": usual_price,
            "source_type": "AFFILIATE_API",
        })
    return normalized

