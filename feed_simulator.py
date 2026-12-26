"""
TrueDrop v3.1 - Simulated Real-Time Amazon / Flipkart / Myntra Price Feed
Every catalog item maps to a real, direct SINGLE-PRODUCT page URL (/dp/, /p/, /buy).
"""

from __future__ import annotations

import random
import re
from typing import Dict, List, Tuple
from urllib.parse import quote_plus

from database import (
    add_price_point,
    clear_all_deals,
    get_price_history,
    list_deals,
    match_and_log_alerts,
    save_deal,
    upsert_product,
)
from detector import analyze_price_drop


def build_product_url(store: str, title: str) -> str:
    """Fallback URL builder for user-submitted custom products without a direct URL."""
    s = store.lower()
    if s == "amazon":
        return f"https://www.amazon.in/s?k={quote_plus(title)}"
    if s == "flipkart":
        return f"https://www.flipkart.com/search?q={quote_plus(title)}"
    if s == "myntra":
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        return f"https://www.myntra.com/{slug}"
    return f"https://www.google.com/search?tbm=shop&q={quote_plus(title)}"


def build_compare_url(title: str) -> str:
    return f"https://www.google.com/search?tbm=shop&q={quote_plus(title)}"


CATALOG: List[Dict] = [
    {
        "sku": "AMZ-TWS-01",
        "title": "boAt Airdopes 141 ANC TWS Earbuds",
        "store": "Amazon",
        "category": "Electronics",
        "listed_mrp": 4490,
        "usual": 1399,
        "url": "https://www.amazon.in/dp/B09N3ZNHTY",
    },
    {
        "sku": "AMZ-SSD-02",
        "title": "Crucial P3 Plus 1TB NVMe M.2 SSD",
        "store": "Amazon",
        "category": "Electronics",
        "listed_mrp": 9800,
        "usual": 5699,
        "url": "https://www.amazon.in/dp/B08TJ2649W",
    },
    {
        "sku": "AMZ-MON-03",
        "title": "LG UltraGear 24 inch IPS Gaming Monitor",
        "store": "Amazon",
        "category": "Electronics",
        "listed_mrp": 19500,
        "usual": 11499,
        "url": "https://www.amazon.in/dp/B08FFWN9M4",
    },
    {
        "sku": "FLK-KEY-04",
        "title": "Redragon K552 Mechanical Keyboard",
        "store": "Flipkart",
        "category": "Electronics",
        "listed_mrp": 4999,
        "usual": 2699,
        "url": "https://www.flipkart.com/redragon-k552-rgb-wired-usb-tenkeyless-gaming-keyboard-compatible-desktop-laptop-mac/p/itmd518d444970a2",
    },
    {
        "sku": "FLK-BAG-05",
        "title": "American Tourister Regus 32L Laptop Backpack",
        "store": "Flipkart",
        "category": "Accessories",
        "listed_mrp": 3299,
        "usual": 1499,
        "url": "https://www.flipkart.com/american-tourister-regus-32-l-laptop-backpack/p/itmf23e326a2f0e0",
    },
    {
        "sku": "FLK-TRM-06",
        "title": "Philips OneBlade QP2525/10 Hybrid Trimmer",
        "store": "Flipkart",
        "category": "Grooming",
        "listed_mrp": 2199,
        "usual": 1249,
        "url": "https://www.flipkart.com/philips-oneblade-qp2525-10-runtime-45-min-trimmer-men/p/itm1c358756094e7",
    },
    {
        "sku": "MYN-SHU-07",
        "title": "Puma Smashic Unisex Sneakers",
        "store": "Myntra",
        "category": "Fashion",
        "listed_mrp": 4499,
        "usual": 2099,
        "url": "https://www.myntra.com/casual-shoes/puma/puma-smashic-brand-logo-printed-casual-sneakers-shoes/21767244/buy",
    },
    {
        "sku": "MYN-TSH-08",
        "title": "HRX Rapid-Dry Running T-Shirt",
        "store": "Myntra",
        "category": "Fashion",
        "listed_mrp": 1299,
        "usual": 499,
        "url": "https://www.myntra.com/tshirts/hrxbyhrithikroshan/hrx-by-hrithik-roshan-men-rapid-dry-running-t-shirt/30390299/buy",
    },
    {
        "sku": "MYN-JCK-09",
        "title": "Roadster Men Charcoal Solid Bomber Jacket",
        "store": "Myntra",
        "category": "Fashion",
        "listed_mrp": 3599,
        "usual": 1399,
        "url": "https://www.myntra.com/jackets/roadster/roadster-men-charcoal-solid-bomber/7839203/buy",
    },
    {
        "sku": "AMZ-WCH-10",
        "title": "Casio G-Shock GBD-200 Sports Watch",
        "store": "Amazon",
        "category": "Accessories",
        "listed_mrp": 12995,
        "usual": 9700,
        "url": "https://www.amazon.in/dp/B098T1KYDN",
    },
    {
        "sku": "FLK-PWR-11",
        "title": "Mi 20000mAh 33W Power Bank",
        "store": "Flipkart",
        "category": "Electronics",
        "listed_mrp": 3999,
        "usual": 2299,
        "url": "https://www.flipkart.com/mi-20000-mah-33-w-power-bank/p/itm4c5cb9edfd200",
    },
    {
        "sku": "MYN-JNS-12",
        "title": "Levi's 511 Slim Fit Stretchable Jeans",
        "store": "Myntra",
        "category": "Fashion",
        "listed_mrp": 3999,
        "usual": 2399,
        "url": "https://www.myntra.com/jeans/levis/levis-men-511-slim-fit-stretchable-jeans/26312626/buy",
    },
]

SKU_DIRECT_URL: Dict[str, str] = {item["sku"]: item["url"] for item in CATALOG}


def seed_catalog_if_empty(db_path=None, force_reset: bool = False) -> None:
    if force_reset:
        clear_all_deals(db_path=db_path)

    existing = list_deals(include_expired=True, limit=5, db_path=db_path)
    rng = random.Random(42)

    for p in CATALOG:
        upsert_product(p, db_path=db_path)
        hist = get_price_history(p["sku"], limit=20, db_path=db_path)
        if not hist:
            for _ in range(18):
                jitter = rng.uniform(-0.06, 0.06)
                add_price_point(p["sku"], round(p["usual"] * (1.0 + jitter), 0), db_path=db_path)

    if not existing or force_reset:
        presets = [
            (CATALOG[0], 749),    # boAt Airdopes: verified loot
            (CATALOG[6], 1199),   # Puma sneakers: verified loot
            (CATALOG[1], 3699),   # Crucial SSD: verified loot
            (CATALOG[4], 1449),   # Backpack: fake MRP
            (CATALOG[8], 1349),   # Jacket: fake MRP
            (CATALOG[3], 2199),   # Keyboard: good drop
        ]
        for prod, price in presets:
            hist = get_price_history(prod["sku"], limit=20, db_path=db_path)
            analysis = analyze_price_drop(price, prod["listed_mrp"], hist)
            save_deal(
                {
                    **prod,
                    **analysis,
                    "current_price": float(price),
                    "history_snapshot": hist[-12:] + [float(price)],
                },
                db_path=db_path,
            )


def generate_live_tick(db_path=None, force_scenario: str | None = None) -> Tuple[dict, List[dict]]:
    prod = random.choice(CATALOG)
    hist = get_price_history(prod["sku"], limit=20, db_path=db_path)
    baseline = prod["usual"]

    scenario = force_scenario or random.choices(
        ["loot", "good", "fake_mrp"],
        weights=[0.48, 0.24, 0.28],
        k=1,
    )[0]

    if scenario == "loot":
        price = round(baseline * random.uniform(0.45, 0.68), 0)
    elif scenario == "good":
        price = round(baseline * random.uniform(0.76, 0.85), 0)
    else:
        price = round(baseline * random.uniform(0.94, 1.04), 0)
        prod = {**prod, "listed_mrp": max(prod["listed_mrp"], round(baseline * 2.3, 0))}

    analysis = analyze_price_drop(price, prod["listed_mrp"], hist)
    deal = save_deal(
        {
            **prod,
            **analysis,
            "current_price": float(price),
            "history_snapshot": hist[-12:] + [float(price)],
        },
        db_path=db_path,
    )
    alerts = match_and_log_alerts(deal, db_path=db_path)
    return deal, alerts
