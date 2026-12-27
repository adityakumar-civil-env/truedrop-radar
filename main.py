"""
TrueDrop v4.0 - Public-Ready Real-Time Loot & Price-Drop Radar
Security hardened with ADMIN_PASSWORD protection on all admin/settings/destructive routes,
plus public Telegram Join URL so visitors can subscribe safely without seeing admin fields.
"""

from __future__ import annotations

import asyncio
import csv
import hmac
import io
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from affiliate import apply_affiliate_tag
from affiliate_api import get_provider_status
from database import (
    EXPIRE_VOTE_THRESHOLD,
    create_alert,
    delete_alert,
    get_conn,
    get_stats,
    init_db,
    list_alerts,
    list_deals,
    list_triggered_alerts,
    match_and_log_alerts,
    save_deal,
    vote_deal,
)
from detector import analyze_price_drop
from feed_simulator import SKU_DIRECT_URL, build_product_url, generate_live_tick, seed_catalog_if_empty
from live_fetcher import fetch_live_rss_deals
from notifier import notify_deal_if_loot, send_telegram_message

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

# Secrets stay server-side only (never leaked via public GET endpoints)
RUNTIME_CONFIG: Dict[str, str] = {
    "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
    "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", "").strip(),
    "telegram_channel_url": os.getenv("TELEGRAM_CHANNEL_URL", "").strip(),
    "amazon_tag": os.getenv("AMAZON_AFFILIATE_TAG", "").strip(),
    "flipkart_affid": os.getenv("FLIPKART_AFFID", "").strip(),
    "myntra_utm": os.getenv("MYNTRA_UTM_SOURCE", "").strip(),
}


def _admin_password() -> str:
    return os.getenv("ADMIN_PASSWORD", "").strip()


def require_admin(x_admin_key: Optional[str]) -> None:
    """Protect sensitive/destructive routes with constant-time password verification."""
    expected = _admin_password()
    if not expected:
        raise HTTPException(
            status_code=403,
            detail="Admin panel is locked. Set ADMIN_PASSWORD in Render Environment Variables to unlock.",
        )
    if not x_admin_key or not hmac.compare_digest(x_admin_key.strip(), expected):
        raise HTTPException(status_code=401, detail="Invalid Admin password.")


def _enrich_deal(deal: dict) -> dict:
    d = dict(deal)
    d["url"] = apply_affiliate_tag(
        d["url"],
        d["store"],
        amazon_tag=RUNTIME_CONFIG["amazon_tag"] or None,
        flipkart_affid=RUNTIME_CONFIG["flipkart_affid"] or None,
        myntra_utm=RUNTIME_CONFIG["myntra_utm"] or None,
    )
    return d


class ConnectionManager:
    def __init__(self):
        self.active: List[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, message: dict) -> None:
        dead: List[WebSocket] = []
        for ws in list(self.active):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()
AUTO_FEED_ENABLED = False
VOTE_COOLDOWN: Dict[str, float] = {}


def _upgrade_legacy_urls() -> None:
    with get_conn() as conn:
        rows = conn.execute("SELECT id, sku, url FROM deals").fetchall()
        for r in rows:
            if r["sku"] in SKU_DIRECT_URL and r["url"] != SKU_DIRECT_URL[r["sku"]]:
                conn.execute("UPDATE deals SET url = ? WHERE id = ?", (SKU_DIRECT_URL[r["sku"]], r["id"]))
            if r["sku"] == "AMZ-SSD-02":
                conn.execute("UPDATE deals SET title = ? WHERE id = ?", ("Samsung 980 SSD 1TB NVMe M.2", r["id"]))


async def _dispatch_deal_notifications(deal: dict) -> dict:
    enriched = _enrich_deal(deal)
    return notify_deal_if_loot(
        enriched,
        bot_token=RUNTIME_CONFIG["telegram_bot_token"] or None,
        chat_id=RUNTIME_CONFIG["telegram_chat_id"] or None,
    )


async def _background_feed_loop():
    # Restart / wake-up par 3 second baad turant live Cuelinks/RSS deals pull karo
    await asyncio.sleep(3)
    try:
        res = await asyncio.to_thread(fetch_live_rss_deals, None, 60, 12)
        loots = [d for d in res["deals"] if d.get("verdict") == "VERIFIED_LOOT"][:3]
        for d in loots:
            await _dispatch_deal_notifications(d)
        if res["deals"] and manager.active:
            await manager.broadcast({
                "event": "new_deal",
                "deal": _enrich_deal(res["deals"][0]),
                "triggered_alerts": [],
                "stats": get_stats(),
            })
    except Exception as e:
        print(f"[TrueDrop ERROR] startup fetch: {e}")

    ticks = 0
    while True:
        await asyncio.sleep(18)
        ticks += 1
        # Optional simulated demo ticks (OFF by default so Telegram never gets fake prices)
        if AUTO_FEED_ENABLED and manager.active:
            deal, alerts = generate_live_tick()
            enriched = _enrich_deal(deal)
            await _dispatch_deal_notifications(enriched)
            await manager.broadcast({
                "event": "new_deal",
                "deal": enriched,
                "triggered_alerts": alerts,
                "stats": get_stats(),
            })
        # Every ~15 min (50 * 18s), auto-pull real public RSS / Partner JSON deals
        if ticks % 50 == 0:
            res = await asyncio.to_thread(fetch_live_rss_deals, None, 60, 12)
            loots = [d for d in res["deals"] if d.get("verdict") == "VERIFIED_LOOT"][:3]
            for d in loots:
                await _dispatch_deal_notifications(d)
            if res["deals"] and manager.active:
                await manager.broadcast({
                    "event": "new_deal",
                    "deal": _enrich_deal(res["deals"][0]),
                    "triggered_alerts": [],
                    "stats": get_stats(),
                })


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_catalog_if_empty()
    _upgrade_legacy_urls()
    task = asyncio.create_task(_background_feed_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(
    title="TrueDrop v4.0 — Real-Time Loot & Price-Drop Radar",
    description="Secure public price-drop tracker with Fake-MRP filtering, WebSockets, direct product links, and Telegram alerts.",
    version="4.0.0",
    lifespan=lifespan,
)

init_db()
seed_catalog_if_empty()
_upgrade_legacy_urls()

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class VoteRequest(BaseModel):
    vote_type: str = Field(..., pattern="^(working|expired)$")


class AlertRequest(BaseModel):
    label: str = Field(..., min_length=2, max_length=80)
    store: str = Field("ALL", pattern="^(ALL|Amazon|Flipkart|Myntra)$")
    category: str = Field("ALL", max_length=40)
    max_price: Optional[float] = Field(None, ge=50, le=500000)
    min_true_drop_pct: float = Field(25.0, ge=5, le=90)
    only_verified: bool = True


class ManualCheckRequest(BaseModel):
    current_price: float = Field(..., gt=0)
    listed_mrp: float = Field(..., gt=0)
    history_prices: List[float] = Field(..., min_length=1)


class CustomDealRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=120)
    store: str = Field("Amazon", pattern="^(Amazon|Flipkart|Myntra)$")
    category: str = Field("Electronics", max_length=40)
    current_price: float = Field(..., gt=0)
    listed_mrp: float = Field(..., gt=0)
    usual_price: float = Field(..., gt=0)
    custom_url: Optional[str] = Field(None, max_length=500)


class SettingsRequest(BaseModel):
    telegram_bot_token: Optional[str] = ""
    telegram_chat_id: Optional[str] = ""
    telegram_channel_url: Optional[str] = ""
    amazon_tag: Optional[str] = ""
    flipkart_affid: Optional[str] = ""
    myntra_utm: Optional[str] = ""


@app.get("/", response_class=HTMLResponse)
def home():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>TrueDrop v4.0 API running. Visit <a href='/docs'>/docs</a></h1>")
    return FileResponse(str(index_path))


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "version": "4.0.0",
        "auto_feed_enabled": AUTO_FEED_ENABLED,
        "connected_clients": len(manager.active),
        "expire_vote_threshold": EXPIRE_VOTE_THRESHOLD,
        "telegram_configured": bool(RUNTIME_CONFIG["telegram_bot_token"] and RUNTIME_CONFIG["telegram_chat_id"]),
    }


@app.get("/api/public-config")
def api_public_config():
    """Safe read-only info exposed to all public visitors (ZERO secrets)."""
    return {
        "telegram_channel_url": RUNTIME_CONFIG["telegram_channel_url"],
        "telegram_active": bool(RUNTIME_CONFIG["telegram_bot_token"] and RUNTIME_CONFIG["telegram_chat_id"]),
        "admin_protected": bool(_admin_password()),
        "auto_feed_enabled": AUTO_FEED_ENABLED,
        "providers": get_provider_status(),
    }


@app.post("/api/admin/verify")
def api_admin_verify(x_admin_key: Optional[str] = Header(default=None)):
    require_admin(x_admin_key)
    return {
        "ok": True,
        "settings": {
            "telegram_configured": bool(RUNTIME_CONFIG["telegram_bot_token"] and RUNTIME_CONFIG["telegram_chat_id"]),
            "telegram_channel_url": RUNTIME_CONFIG["telegram_channel_url"],
            "amazon_tag": RUNTIME_CONFIG["amazon_tag"],
            "flipkart_affid": RUNTIME_CONFIG["flipkart_affid"],
            "myntra_utm": RUNTIME_CONFIG["myntra_utm"],
        },
        "auto_feed_enabled": AUTO_FEED_ENABLED,
        "providers": get_provider_status(),
    }


@app.post("/api/settings")
def api_save_settings(req: SettingsRequest, x_admin_key: Optional[str] = Header(default=None)):
    require_admin(x_admin_key)
    if req.telegram_bot_token and req.telegram_bot_token.strip():
        RUNTIME_CONFIG["telegram_bot_token"] = req.telegram_bot_token.strip()
    if req.telegram_chat_id and req.telegram_chat_id.strip():
        RUNTIME_CONFIG["telegram_chat_id"] = req.telegram_chat_id.strip()
    if req.telegram_channel_url is not None:
        RUNTIME_CONFIG["telegram_channel_url"] = req.telegram_channel_url.strip()
    if req.amazon_tag is not None:
        RUNTIME_CONFIG["amazon_tag"] = req.amazon_tag.strip()
    if req.flipkart_affid is not None:
        RUNTIME_CONFIG["flipkart_affid"] = req.flipkart_affid.strip()
    if req.myntra_utm is not None:
        RUNTIME_CONFIG["myntra_utm"] = req.myntra_utm.strip()
    return {"saved": True, "public_config": api_public_config()}


@app.post("/api/telegram/test")
def api_test_telegram(x_admin_key: Optional[str] = Header(default=None)):
    require_admin(x_admin_key)
    return send_telegram_message(
        "<b>TrueDrop v4.0 Connected!</b>\nInstant loot alerts are active on this Telegram chat.",
        bot_token=RUNTIME_CONFIG["telegram_bot_token"] or None,
        chat_id=RUNTIME_CONFIG["telegram_chat_id"] or None,
    )


@app.post("/api/fetch-live")
async def api_fetch_live(x_admin_key: Optional[str] = Header(default=None)):
    require_admin(x_admin_key)
    result = fetch_live_rss_deals(max_items=6)
    enriched_deals = [_enrich_deal(d) for d in result["deals"]]
    if enriched_deals:
        for d in enriched_deals[:2]:
            await _dispatch_deal_notifications(d)
        await manager.broadcast({
            "event": "new_deal",
            "deal": enriched_deals[0],
            "triggered_alerts": [],
            "stats": get_stats(),
        })
    return {
        "fetched_count": result["fetched_count"],
        "errors": result["errors"],
        "stats": get_stats(),
    }


@app.get("/api/stats")
def api_stats():
    return get_stats()


@app.get("/api/deals")
def api_deals(
    store: Optional[str] = Query("ALL"),
    category: Optional[str] = Query("ALL"),
    verdict: Optional[str] = Query("ALL"),
    source_filter: Optional[str] = Query("ALL"),
    search: Optional[str] = Query(""),
    sort_by: str = Query("newest", pattern="^(newest|score|drop|price_low)$"),
    include_expired: bool = Query(False),
    limit: int = Query(50, ge=1, le=100),
):
    deals = list_deals(
        store=store,
        category=category,
        verdict=verdict,
        source_filter=source_filter,
        search=search,
        sort_by=sort_by,
        include_expired=include_expired,
        limit=limit,
    )
    return {"deals": [_enrich_deal(d) for d in deals], "stats": get_stats()}


@app.post("/api/deals/custom")
async def api_add_custom_deal(req: CustomDealRequest):
    u = float(req.usual_price)
    history = [round(u * f, 0) for f in (0.97, 1.02, 0.99, 1.01, 1.0, 0.98, 1.03, 0.99, 1.0, 1.01)]
    analysis = analyze_price_drop(req.current_price, req.listed_mrp, history)

    raw_url = (req.custom_url or "").strip()
    product_url = raw_url if raw_url.startswith(("http://", "https://")) else build_product_url(req.store, req.title)

    deal = save_deal({
        "sku": f"CUSTOM-{int(time.time())}",
        "title": req.title.strip(),
        "store": req.store,
        "category": req.category,
        "url": product_url,
        "current_price": float(req.current_price),
        "listed_mrp": float(req.listed_mrp),
        "history_snapshot": history + [float(req.current_price)],
        "source_type": "USER",
        **analysis,
    })
    enriched = _enrich_deal(deal)
    alerts = match_and_log_alerts(enriched)
    await _dispatch_deal_notifications(enriched)
    await manager.broadcast({
        "event": "new_deal",
        "deal": enriched,
        "triggered_alerts": alerts,
        "stats": get_stats(),
    })
    return {"deal": enriched, "triggered_alerts": alerts, "stats": get_stats()}


@app.post("/api/deals/{deal_id}/vote")
async def api_vote_deal(deal_id: int, req: VoteRequest, request: Request):
    client_ip = request.client.host if request and request.client else "local"
    vkey = f"{client_ip}:{deal_id}"
    now = time.time()
    if now - VOTE_COOLDOWN.get(vkey, 0.0) < 30.0:
        raise HTTPException(status_code=429, detail="You already voted on this deal recently.")
    VOTE_COOLDOWN[vkey] = now
    updated = vote_deal(deal_id, req.vote_type)
    if not updated:
        raise HTTPException(status_code=404, detail="Deal not found")
    enriched = _enrich_deal(updated)
    await manager.broadcast({"event": "deal_updated", "deal": enriched, "stats": get_stats()})
    return {"deal": enriched, "stats": get_stats()}


@app.post("/api/simulate")
async def api_simulate(
    scenario: Optional[str] = Query(None, pattern="^(loot|good|fake_mrp)$"),
    x_admin_key: Optional[str] = Header(default=None),
):
    require_admin(x_admin_key)
    deal, alerts = generate_live_tick(force_scenario=scenario)
    enriched = _enrich_deal(deal)
    await _dispatch_deal_notifications(enriched)
    await manager.broadcast({
        "event": "new_deal",
        "deal": enriched,
        "triggered_alerts": alerts,
        "stats": get_stats(),
    })
    return {"deal": enriched, "triggered_alerts": alerts, "stats": get_stats()}


@app.post("/api/reset-demo")
async def api_reset_demo(x_admin_key: Optional[str] = Header(default=None)):
    require_admin(x_admin_key)
    seed_catalog_if_empty(force_reset=True)
    await manager.broadcast({"event": "reset", "stats": get_stats()})
    return {"reset": True, "stats": get_stats()}


@app.post("/api/toggle-feed")
def api_toggle_feed(x_admin_key: Optional[str] = Header(default=None)):
    require_admin(x_admin_key)
    global AUTO_FEED_ENABLED
    AUTO_FEED_ENABLED = not AUTO_FEED_ENABLED
    return {"auto_feed_enabled": AUTO_FEED_ENABLED}


@app.post("/api/check-deal")
def api_check_deal(req: ManualCheckRequest):
    return analyze_price_drop(
        current_price=req.current_price,
        listed_mrp=req.listed_mrp,
        history_prices=req.history_prices,
    )


@app.get("/api/alerts")
def api_list_alerts():
    return {"alerts": list_alerts(), "triggered": list_triggered_alerts(limit=20)}


@app.post("/api/alerts")
def api_create_alert(req: AlertRequest):
    created = create_alert(req.model_dump())
    return {"alert": created, "stats": get_stats()}


@app.delete("/api/alerts/{alert_id}")
def api_delete_alert(alert_id: int, x_admin_key: Optional[str] = Header(default=None)):
    require_admin(x_admin_key)
    ok = delete_alert(alert_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    return {"deleted": True, "stats": get_stats()}


@app.get("/api/export-csv")
def api_export_csv():
    deals = [_enrich_deal(d) for d in list_deals(include_expired=True, limit=250)]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "ID", "Store", "Category", "Title", "Product_URL", "Current_INR", "Median_INR",
        "MRP_INR", "MRP_Discount_Pct", "True_Drop_Pct", "Robust_Z",
        "Loot_Score", "Verdict", "Working_Votes", "Expired_Votes", "Expired", "Created_At"
    ])
    for d in deals:
        writer.writerow([
            d["id"], d["store"], d["category"], d["title"], d["url"],
            d["current_price"], d["median_price"], d["listed_mrp"],
            d["mrp_discount_pct"], d["true_drop_pct"], d["robust_z"],
            d["loot_score"], d["verdict"], d["working_votes"],
            d["expired_votes"], d["is_expired"], d["created_at"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=truedrop_deals.csv"},
    )


@app.websocket("/ws/live")
async def websocket_endpoint(ws: WebSocket):
    await manager.connect(ws)
    try:
        await ws.send_json({
            "event": "connected",
            "stats": get_stats(),
            "auto_feed_enabled": AUTO_FEED_ENABLED,
        })
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_json({"event": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(ws)
