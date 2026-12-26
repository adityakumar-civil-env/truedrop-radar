"""
TrueDrop v4.0 - Pluggable Official Affiliate & Partner Product API Adapter
Verified schema support for:
  - Cuelinks API v3 (/pub_api/v3/offers: original_price, discount_price, categories, campaign_name, tracking_url)
  - Generic Partner JSON Feeds (current_price / listed_mrp / url)
  - Amazon PA-API 5.0 status tracking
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


def _to_float(val) -> float | None:
    if val is None or val == "":
        return None
    try:
        cleaned = str(val).replace(",", "").replace("₹", "").strip()
        num = float(cleaned)
        return num if num > 0 else None
    except (ValueError, TypeError):
        return None


def _pick_category(raw_cat, title: str) -> str:
    if isinstance(raw_cat, list) and raw_cat:
        first = raw_cat[0]
        if isinstance(first, dict) and first.get("name"):
            return str(first["name"]).strip()
        if isinstance(first, str) and first.strip():
            return first.strip()
    elif isinstance(raw_cat, dict) and raw_cat.get("name"):
        return str(raw_cat["name"]).strip()
    elif isinstance(raw_cat, str) and raw_cat.strip():
        return raw_cat.strip()

    t = title.lower()
    if any(k in t for k in ("shampoo", "lip", "cream", "serum", "beauty", "skin", "hair", "tint")):
        return "Beauty"
    if any(k in t for k in ("shirt", "jeans", "shoe", "sneaker", "dress", "kurta", "jacket", "bag")):
        return "Fashion"
    return "Electronics"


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
    Fetch normalized deals from Cuelinks API v3 or any partner JSON endpoint.
    Uses exact Cuelinks v3 fields: original_price, discount_price, tracking_url, campaign_name, categories.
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

    normalized = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "live").lower()
        if status in ("expired", "inactive", "paused"):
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

        # Exact Cuelinks v3 numeric fields first, regex fallback only if missing
        current_price = _to_float(item.get("discount_price")) or _to_float(item.get("current_price")) or _to_float(item.get("sale_price")) or _to_float(item.get("price"))
        listed_mrp = _to_float(item.get("original_price")) or _to_float(item.get("listed_mrp")) or _to_float(item.get("mrp"))

        if current_price is None:
            prices = _extract_prices(f"{title} {desc}")
            if not prices:
                continue
            current_price = prices[0]
            if listed_mrp is None:
                listed_mrp = max(prices) if len(prices) >= 2 else round(current_price * 1.5, 0)
        elif listed_mrp is None or listed_mrp < current_price:
            listed_mrp = current_price

        usual_price = _to_float(item.get("usual_price")) or max(current_price * 1.25, listed_mrp * 0.8)

        store_raw = item.get("store") or item.get("campaign_name") or item.get("merchant") or ""
        if isinstance(store_raw, dict):
            store_raw = store_raw.get("name", "")
        store_low = f"{store_raw} {title} {url}".lower()
        if "flipkart" in store_low:
            store = "Flipkart"
        elif "myntra" in store_low:
            store = "Myntra"
        elif "amazon" in store_low:
            store = "Amazon"
        else:
            store = str(store_raw).strip().title() or "Partner"

        normalized.append({
            "title": title[:120],
            "store": store,
            "category": _pick_category(item.get("categories") or item.get("category"), title),
            "url": url,
            "current_price": current_price,
            "listed_mrp": max(listed_mrp, current_price),
            "usual_price": usual_price,
            "source_type": "AFFILIATE_API",
        })
    return normalized

