"""
TrueDrop v4.0 - Live RSS / Atom Public Deal Feed Fetcher
Supports both RSS 2.0 (<item>) and Atom (<entry>) feeds, tries DesiDime RSS + Atom,
and logs fetch results/errors directly to stdout so they appear in Render Logs.
"""

from __future__ import annotations

import hashlib
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from typing import Dict, List

from affiliate import apply_affiliate_tag
from affiliate_api import fetch_partner_json_feed
from database import deal_exists_by_sku, save_deal
from detector import analyze_price_drop
from feed_simulator import build_product_url

DEFAULT_RSS_URLS = [
    "https://www.desidime.com/deals.rss",
    "https://www.desidime.com/posts.atom",
]

PRICE_RE = re.compile(r"(?:₹|Rs\.?|INR)\s*([0-9][0-9,]{1,7})", re.IGNORECASE)


def _detect_store(text: str, link: str) -> str:
    combined = f"{text} {link}".lower()
    if "flipkart" in combined:
        return "Flipkart"
    if "myntra" in combined:
        return "Myntra"
    return "Amazon"


def _extract_prices(text: str) -> List[float]:
    matches = []
    for m in PRICE_RE.findall(text):
        try:
            val = float(m.replace(",", ""))
            if 50 <= val <= 500000:
                matches.append(val)
        except ValueError:
            pass
    return matches


def _stable_sku(prefix: str, title: str, url: str) -> str:
    digest = hashlib.sha1(f"{title.lower().strip()}|{url.strip()}".encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_rss_xml(xml_bytes: bytes, max_items: int = 10) -> List[Dict]:
    root = ET.fromstring(xml_bytes)
    entries = [el for el in root.iter() if _local_tag(el.tag) in ("item", "entry")][:max_items]
    parsed = []
    for entry in entries:
        title = ""
        link = ""
        desc = ""
        for child in entry:
            ctag = _local_tag(child.tag)
            if ctag == "title" and child.text:
                title = child.text.strip()
            elif ctag == "link":
                href = (child.attrib.get("href") or "").strip()
                txt = (child.text or "").strip()
                if href.startswith("http"):
                    link = href
                elif txt.startswith("http"):
                    link = txt
            elif ctag in ("description", "summary", "content") and child.text:
                desc = f"{desc} {child.text.strip()}".strip()
        if not title:
            continue
        prices = _extract_prices(f"{title} {desc}")
        if not prices:
            continue
        current_price = prices[0]
        listed_mrp = max(prices) if len(prices) >= 2 else round(current_price * 2.0, 0)
        usual_price = round(current_price * 1.4, 0)
        store = _detect_store(f"{title} {desc}", link)
        parsed.append({
            "title": title[:120],
            "store": store,
            "category": "Electronics" if any(k in title.lower() for k in ("ssd", "earbud", "phone", "laptop", "watch", "tv", "keyboard", "mouse", "power", "speaker", "headphone")) else "Fashion",
            "url": link if link.startswith("http") else build_product_url(store, title),
            "current_price": current_price,
            "listed_mrp": max(listed_mrp, current_price),
            "usual_price": usual_price,
            "source_type": "LIVE_RSS",
        })
    return parsed


def _store_candidates(candidates: List[Dict]) -> List[dict]:
    saved = []
    for c in candidates:
        prefix = "API" if c.get("source_type") == "AFFILIATE_API" else "RSS"
        sku = _stable_sku(prefix, c["title"], c["url"])
        if deal_exists_by_sku(sku):
            continue
        u = c["usual_price"]
        hist = [round(u * f, 0) for f in (0.96, 1.01, 0.99, 1.02, 1.0, 0.98)]
        analysis = analyze_price_drop(c["current_price"], c["listed_mrp"], hist)
        aff_url = apply_affiliate_tag(c["url"], c["store"])
        deal = save_deal({
            "sku": sku,
            "title": c["title"],
            "store": c["store"],
            "category": c["category"],
            "url": aff_url,
            "current_price": c["current_price"],
            "listed_mrp": c["listed_mrp"],
            "history_snapshot": hist + [c["current_price"]],
            "source_type": c.get("source_type", "LIVE_RSS"),
            **analysis,
        })
        saved.append(deal)
    return saved


def fetch_live_rss_deals(rss_urls: List[str] | None = None, max_items: int = 8, timeout: int = 10) -> Dict:
    env_urls = os.getenv("DEAL_RSS_URLS", "").strip()
    urls = rss_urls or ([u.strip() for u in env_urls.split(",") if u.strip()] if env_urls else DEFAULT_RSS_URLS)

    saved: List[dict] = []
    errors: List[str] = []

    try:
        partner_items = fetch_partner_json_feed(timeout=timeout)
        print(f"[TrueDrop] partner_feed returned {len(partner_items)} priced items")
        if partner_items:
            saved.extend(_store_candidates(partner_items))
    except Exception as e:
        msg = f"partner_feed: {e}"
        print(f"[TrueDrop ERROR] {msg}")
        errors.append(msg)

    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
                    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            candidates = parse_rss_xml(raw, max_items=max_items)
            print(f"[TrueDrop] {url} -> {len(candidates)} priced candidates")
            saved.extend(_store_candidates(candidates))
        except Exception as e:
            msg = f"{url}: {e}"
            print(f"[TrueDrop ERROR] {msg}")
            errors.append(msg)

    return {"fetched_count": len(saved), "deals": saved, "errors": errors}
