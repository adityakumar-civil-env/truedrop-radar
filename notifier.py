"""
TrueDrop v3 - Telegram Bot Instant Alert Integration
Zero extra dependencies (uses Python stdlib urllib). Sends rich formatted loot alerts
and supports a test ping from the dashboard.
"""

from __future__ import annotations

import html
import json
import os
import urllib.error
import urllib.request
from typing import Dict, Optional


def format_loot_message(deal: dict, url_override: str | None = None) -> str:
    link = html.escape(url_override or deal["url"])
    title = html.escape(deal["title"])
    store = html.escape(deal["store"])
    verdict = deal["verdict"].replace("_", " ")
    return (
        f"<b>{verdict} ({store})</b>\n"
        f"{title}\n\n"
        f"<b>Price:</b> ₹{deal['current_price']:,.0f} "
        f"(Median: ₹{deal['median_price']:,.0f} | MRP: ₹{deal['listed_mrp']:,.0f})\n"
        f"<b>True Drop:</b> {deal['true_drop_pct']:.1f}% | <b>Score:</b> {deal['loot_score']}/100\n"
        f"<i>{html.escape(deal['reason'])}</i>\n"
        f"<a href=\"{link}\">View Product on {store}</a>"
    )


def send_telegram_message(
    text: str,
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
    timeout: int = 8,
) -> Dict:
    token = (bot_token if bot_token is not None else os.getenv("TELEGRAM_BOT_TOKEN", "")).strip()
    cid = (chat_id if chat_id is not None else os.getenv("TELEGRAM_CHAT_ID", "")).strip()

    if not token or not cid:
        return {
            "sent": False,
            "reason": "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not configured.",
        }

    endpoint = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({
        "chat_id": cid,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }).encode("utf-8")

    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="ignore"))
            return {"sent": bool(body.get("ok")), "response": body}
    except urllib.error.HTTPError as e:
        return {"sent": False, "reason": f"Telegram HTTP {e.code}"}
    except Exception as e:
        return {"sent": False, "reason": str(e)}


def notify_deal_if_loot(
    deal: dict,
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
    min_score: int = 75,
) -> Dict:
    if deal.get("source_type") == "DEMO":
        return {"sent": False, "reason": "Skipped DEMO deal (only real LIVE/USER deals sent to Telegram)."}
    if deal.get("verdict") != "VERIFIED_LOOT" or deal.get("loot_score", 0) < min_score:
        return {"sent": False, "reason": "Below loot alert threshold."}
    msg = format_loot_message(deal)
    return send_telegram_message(msg, bot_token=bot_token, chat_id=chat_id)
