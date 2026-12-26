# TrueDrop v3 — Real-Time Loot & Price-Drop Radar

Production-ready **Python + FastAPI + WebSockets + SQLite** app with:
- **Live Public RSS Deal Feed (`live_fetcher.py`)** + safe fallback simulator (`feed_simulator.py`)
- **Telegram Bot Instant Alerts (`notifier.py`)** — sends HTML-formatted alerts to your Telegram channel/DM when a `VERIFIED_LOOT` (score ≥ 75) hits
- **Affiliate Link Monetization (`affiliate.py`)** — auto-attaches Amazon (`?tag=`), Flipkart (`&affid=`), and Myntra (`utm_source=`) tags to outgoing links
- **Rolling-Median Fake-MRP Filter (`detector.py`)** — robust MAD Z-score separates fake inflated-MRP discounts from genuine flash crashes
- **One-Click Cloud Deploy (`render.yaml` & `Procfile`)** — ready to deploy free on Render

## Quick Start (Windows / macOS / Linux)
```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m uvicorn main:app --reload
```
Open: `http://127.0.0.1:8000` (Dashboard) | `http://127.0.0.1:8000/docs` (Swagger API)

## Telegram Bot Setup (2 minutes)
1. Open Telegram → search **`@BotFather`** → `/newbot` → copy your **Bot Token**.
2. Send any message to your bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` to copy your **`chat_id`**.
3. Paste both into the **Integrations & Monetization** panel on the TrueDrop dashboard (or set `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` in Render env vars) and click **Test Telegram Ping**.

## Deploy Live on Render
1. Push this folder to a GitHub repo.
2. On Render → **New → Blueprint** → select the repo (`render.yaml` auto-configures build, start, and `/api/health`).
3. Add optional env vars: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `AMAZON_AFFILIATE_TAG`, `FLIPKART_AFFID`, `MYNTRA_UTM_SOURCE`.
