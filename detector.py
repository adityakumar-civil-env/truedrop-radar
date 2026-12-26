"""
TrueDrop - Fake-MRP Filter & True Loot Detection Engine
Compares current price against rolling historical median + MAD-based robust Z-score
so inflated MRPs cannot masquerade as real discounts.
"""

from __future__ import annotations

import statistics
from typing import Dict, List


def analyze_price_drop(
    current_price: float,
    listed_mrp: float,
    history_prices: List[float],
    min_true_drop_pct: float = 25.0,
) -> Dict:
    """
    Evaluate whether a price drop is a Verified Loot, Good Deal, Normal, or Fake-MRP Trick.

    Returns:
      - mrp_discount_pct: advertised discount off listed MRP
      - median_price: rolling historical median (baseline)
      - true_drop_pct: actual drop relative to historical median
      - robust_z: MAD-based robust Z-score (negative means below baseline)
      - loot_score: 0..100 composite score
      - verdict: 'VERIFIED_LOOT' | 'GOOD_DROP' | 'FAKE_MRP' | 'NORMAL'
      - reason: human-readable explanation
    """
    current_price = float(current_price)
    listed_mrp = max(float(listed_mrp), current_price)
    mrp_discount_pct = round(((listed_mrp - current_price) / listed_mrp) * 100.0, 1) if listed_mrp > 0 else 0.0

    clean_hist = [float(p) for p in history_prices if p and p > 0]
    if not clean_hist:
        clean_hist = [listed_mrp]

    median_price = float(statistics.median(clean_hist))
    true_drop_pct = round(((median_price - current_price) / median_price) * 100.0, 1) if median_price > 0 else 0.0

    abs_devs = [abs(p - median_price) for p in clean_hist]
    mad = float(statistics.median(abs_devs))
    if mad > 1e-6:
        robust_z = round(0.6745 * (current_price - median_price) / mad, 2)
    else:
        # Fallback if price was completely flat historically
        scale = max(median_price * 0.05, 1.0)
        robust_z = round((current_price - median_price) / scale, 2)

    # Detect fake-MRP inflation: advertised discount looks huge (>= 40%)
    # while current price is near or even above historical median (< 10% real drop)
    if mrp_discount_pct >= 40.0 and true_drop_pct < 10.0:
        verdict = "FAKE_MRP"
        loot_score = max(5, min(28, int(20 + true_drop_pct)))
        reason = (
            f"Fake MRP trick: Listed {mrp_discount_pct:.0f}% off MRP, "
            f"but only {max(0.0, true_drop_pct):.1f}% vs historical median ₹{median_price:,.0f}."
        )
    elif true_drop_pct >= min_true_drop_pct and (robust_z <= -1.8 or true_drop_pct >= 35.0):
        verdict = "VERIFIED_LOOT"
        score = 65 + (true_drop_pct - min_true_drop_pct) * 0.9 + min(15.0, abs(robust_z) * 2.5)
        loot_score = int(max(70, min(99, round(score))))
        reason = (
            f"True loot! {true_drop_pct:.1f}% below median ₹{median_price:,.0f} "
            f"(robust Z = {robust_z})."
        )
    elif true_drop_pct >= 12.0:
        verdict = "GOOD_DROP"
        loot_score = int(max(40, min(69, round(38 + true_drop_pct * 1.1))))
        reason = f"Genuine drop of {true_drop_pct:.1f}% below median ₹{median_price:,.0f}."
    else:
        verdict = "NORMAL"
        loot_score = int(max(5, min(39, round(18 + max(0.0, true_drop_pct) * 1.5))))
        reason = f"Near usual price (median ₹{median_price:,.0f})."

    return {
        "mrp_discount_pct": mrp_discount_pct,
        "median_price": round(median_price, 2),
        "true_drop_pct": true_drop_pct,
        "robust_z": robust_z,
        "loot_score": loot_score,
        "verdict": verdict,
        "reason": reason,
    }
