# TrueDrop v4.0 — Real-Time Price-Drop & Fake-MRP Radar

Security-hardened **Python + FastAPI + WebSockets + SQLite** deal tracker built for Indian shoppers (Amazon.in, Flipkart, Myntra).

## Key Features
- **Rolling-Median + MAD Z-Score Fake-MRP Filter (`detector.py`)**: Separates genuine flash drops from inflated-MRP tricks.
- **Honest `LIVE` / `USER VERIFIED` / `DEMO PRICE` Badges**: Demo deals are strictly blocked from sending Telegram alerts.
- **Password-Protected Admin Panel (`ADMIN_PASSWORD`)**: Protects Telegram Bot Token, Chat ID, Affiliate tags, RSS sync, simulation, and reset routes with constant-time `hmac.compare_digest` checks.
- **XSS-Safe UI + Vote Rate Limiting**: Escapes all user-submitted content, restricts URLs to `http(s)://`, and prevents rapid duplicate voting (`429`).
- **Live Data Adapters (`live_fetcher.py`, `affiliate_api.py`)**: Background public RSS polling every 15 minutes with deduplication, plus plug-and-play slots for **Amazon PA-API** and **Cuelinks / Partner JSON Feeds**.
- **Public Telegram Alerts Card**: Clean one-click `Join on Telegram` CTA powered by `TELEGRAM_CHANNEL_URL`.

## Quick Start (Windows / macOS / Linux)
```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m uvicorn main:app --reload
```

## Render Environment Variables
- `ADMIN_PASSWORD` — strong secret to unlock the Admin modal
- `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` — bot alert credentials
- `TELEGRAM_CHANNEL_URL` — public `https://t.me/...` invite link for visitors
- `AMAZON_AFFILIATE_TAG` — e.g. `truedropradar-21`
- Optional live APIs: `DEAL_RSS_URLS`, `PARTNER_FEED_URL`, `PARTNER_API_KEY`, `AMAZON_PAAPI_ACCESS_KEY`, `AMAZON_PAAPI_SECRET_KEY`

*Affiliate Disclosure: As an Amazon Associate I earn from qualifying purchases.*
