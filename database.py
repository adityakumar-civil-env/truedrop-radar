"""
TrueDrop v2 - SQLite Persistence Layer
Properly closes every SQLite connection (fixes Windows WinError 32 file locks)
and supports sorting, search, custom deals, crowd voting, and reset-demo.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, List, Optional

DB_PATH = Path(__file__).resolve().parent / "data" / "truedrop.db"
EXPIRE_VOTE_THRESHOLD = 3


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


@contextmanager
def get_conn(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    path = db_path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                sku TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                store TEXT NOT NULL,
                category TEXT NOT NULL,
                url TEXT NOT NULL,
                listed_mrp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT NOT NULL,
                price REAL NOT NULL,
                recorded_at TEXT NOT NULL,
                FOREIGN KEY (sku) REFERENCES products(sku)
            );

            CREATE TABLE IF NOT EXISTS deals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT NOT NULL,
                title TEXT NOT NULL,
                store TEXT NOT NULL,
                category TEXT NOT NULL,
                url TEXT NOT NULL,
                current_price REAL NOT NULL,
                listed_mrp REAL NOT NULL,
                median_price REAL NOT NULL,
                mrp_discount_pct REAL NOT NULL,
                true_drop_pct REAL NOT NULL,
                robust_z REAL NOT NULL,
                loot_score INTEGER NOT NULL,
                verdict TEXT NOT NULL,
                reason TEXT NOT NULL,
                history_snapshot TEXT NOT NULL,
                working_votes INTEGER DEFAULT 0,
                expired_votes INTEGER DEFAULT 0,
                is_expired INTEGER DEFAULT 0,
                source_type TEXT DEFAULT 'DEMO',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS watchlist_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT NOT NULL,
                store TEXT DEFAULT 'ALL',
                category TEXT DEFAULT 'ALL',
                max_price REAL,
                min_true_drop_pct REAL DEFAULT 25.0,
                only_verified INTEGER DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS triggered_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id INTEGER NOT NULL,
                deal_id INTEGER NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (alert_id) REFERENCES watchlist_alerts(id),
                FOREIGN KEY (deal_id) REFERENCES deals(id)
            );
            """
        )
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(deals)").fetchall()}
        if "source_type" not in cols:
            conn.execute("ALTER TABLE deals ADD COLUMN source_type TEXT DEFAULT 'DEMO'")


def clear_all_deals(db_path: Optional[Path] = None) -> None:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM triggered_alerts")
        conn.execute("DELETE FROM deals")


def upsert_product(product: dict, db_path: Optional[Path] = None) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO products (sku, title, store, category, url, listed_mrp)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(sku) DO UPDATE SET
                title = excluded.title,
                store = excluded.store,
                category = excluded.category,
                url = excluded.url,
                listed_mrp = excluded.listed_mrp
            """,
            (
                product["sku"],
                product["title"],
                product["store"],
                product["category"],
                product["url"],
                float(product["listed_mrp"]),
            ),
        )


def add_price_point(sku: str, price: float, db_path: Optional[Path] = None) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO price_history (sku, price, recorded_at) VALUES (?, ?, ?)",
            (sku, float(price), utc_now()),
        )


def get_price_history(sku: str, limit: int = 30, db_path: Optional[Path] = None) -> List[float]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT price FROM price_history WHERE sku = ? ORDER BY id DESC LIMIT ?",
            (sku, int(limit)),
        ).fetchall()
    return [float(r["price"]) for r in reversed(rows)]


def save_deal(deal: dict, db_path: Optional[Path] = None) -> dict:
    created_at = utc_now()
    snapshot = json.dumps(deal.get("history_snapshot", []))
    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO deals (
                sku, title, store, category, url, current_price, listed_mrp, median_price,
                mrp_discount_pct, true_drop_pct, robust_z, loot_score, verdict, reason,
                history_snapshot, working_votes, expired_votes, is_expired, source_type, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?)
            """,
            (
                deal["sku"],
                deal["title"],
                deal["store"],
                deal["category"],
                deal["url"],
                float(deal["current_price"]),
                float(deal["listed_mrp"]),
                float(deal["median_price"]),
                float(deal["mrp_discount_pct"]),
                float(deal["true_drop_pct"]),
                float(deal["robust_z"]),
                int(deal["loot_score"]),
                deal["verdict"],
                deal["reason"],
                snapshot,
                deal.get("source_type", "DEMO"),
                created_at,
            ),
        )
        deal_id = int(cur.lastrowid)
    return get_deal(deal_id, db_path=db_path)


def _row_to_deal(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"],
        "sku": r["sku"],
        "title": r["title"],
        "store": r["store"],
        "category": r["category"],
        "url": r["url"],
        "current_price": r["current_price"],
        "listed_mrp": r["listed_mrp"],
        "median_price": r["median_price"],
        "mrp_discount_pct": r["mrp_discount_pct"],
        "true_drop_pct": r["true_drop_pct"],
        "robust_z": r["robust_z"],
        "loot_score": r["loot_score"],
        "verdict": r["verdict"],
        "reason": r["reason"],
        "history_snapshot": json.loads(r["history_snapshot"]),
        "working_votes": r["working_votes"],
        "expired_votes": r["expired_votes"],
        "is_expired": bool(r["is_expired"]),
        "source_type": r["source_type"] if "source_type" in r.keys() else "DEMO",
        "created_at": r["created_at"],
    }


def get_deal(deal_id: int, db_path: Optional[Path] = None) -> Optional[dict]:
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT * FROM deals WHERE id = ?", (int(deal_id),)).fetchone()
    return _row_to_deal(r) if r else None


def list_deals(
    store: Optional[str] = None,
    category: Optional[str] = None,
    verdict: Optional[str] = None,
    source_filter: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "newest",
    include_expired: bool = False,
    limit: int = 40,
    db_path: Optional[Path] = None,
) -> List[dict]:
    clauses = []
    params = []
    if not include_expired:
        clauses.append("is_expired = 0")
    if store and store.upper() != "ALL":
        clauses.append("LOWER(store) = LOWER(?)")
        params.append(store)
    if category and category.upper() != "ALL":
        clauses.append("LOWER(category) = LOWER(?)")
        params.append(category)
    if verdict and verdict.upper() != "ALL":
        clauses.append("UPPER(verdict) = UPPER(?)")
        params.append(verdict)
    if source_filter and source_filter.upper() == "LIVE":
        clauses.append("source_type IN ('LIVE_RSS', 'AFFILIATE_API', 'USER')")
    elif source_filter and source_filter.upper() == "DEMO":
        clauses.append("source_type = 'DEMO'")
    if search and search.strip():
        clauses.append("LOWER(title) LIKE ?")
        params.append(f"%{search.strip().lower()}%")

    order_map = {
        "newest": "id DESC",
        "score": "loot_score DESC, id DESC",
        "drop": "true_drop_pct DESC, id DESC",
        "price_low": "current_price ASC, id DESC",
    }
    order_sql = order_map.get(sort_by, "id DESC")

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"SELECT * FROM deals {where} ORDER BY {order_sql} LIMIT ?"
    params.append(int(limit))

    with get_conn(db_path) as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [_row_to_deal(r) for r in rows]


def vote_deal(deal_id: int, vote_type: str, db_path: Optional[Path] = None) -> Optional[dict]:
    if vote_type not in ("working", "expired"):
        raise ValueError("vote_type must be 'working' or 'expired'")

    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM deals WHERE id = ?", (int(deal_id),)).fetchone()
        if not row:
            return None
        w = int(row["working_votes"]) + (1 if vote_type == "working" else 0)
        e = int(row["expired_votes"]) + (1 if vote_type == "expired" else 0)
        expired_flag = 1 if (e >= EXPIRE_VOTE_THRESHOLD and e > w) else int(row["is_expired"])
        conn.execute(
            "UPDATE deals SET working_votes = ?, expired_votes = ?, is_expired = ? WHERE id = ?",
            (w, e, expired_flag, int(deal_id)),
        )
    return get_deal(deal_id, db_path=db_path)


def create_alert(alert: dict, db_path: Optional[Path] = None) -> dict:
    created_at = utc_now()
    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO watchlist_alerts (label, store, category, max_price, min_true_drop_pct, only_verified, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                alert["label"].strip(),
                alert.get("store", "ALL"),
                alert.get("category", "ALL"),
                float(alert["max_price"]) if alert.get("max_price") is not None else None,
                float(alert.get("min_true_drop_pct", 25.0)),
                1 if alert.get("only_verified", True) else 0,
                created_at,
            ),
        )
        aid = int(cur.lastrowid)
    return {
        "id": aid,
        "label": alert["label"].strip(),
        "store": alert.get("store", "ALL"),
        "category": alert.get("category", "ALL"),
        "max_price": alert.get("max_price"),
        "min_true_drop_pct": float(alert.get("min_true_drop_pct", 25.0)),
        "only_verified": bool(alert.get("only_verified", True)),
        "created_at": created_at,
    }


def list_alerts(db_path: Optional[Path] = None) -> List[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM watchlist_alerts ORDER BY id DESC").fetchall()
    return [
        {
            "id": r["id"],
            "label": r["label"],
            "store": r["store"],
            "category": r["category"],
            "max_price": r["max_price"],
            "min_true_drop_pct": r["min_true_drop_pct"],
            "only_verified": bool(r["only_verified"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def delete_alert(alert_id: int, db_path: Optional[Path] = None) -> bool:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM triggered_alerts WHERE alert_id = ?", (int(alert_id),))
        cur = conn.execute("DELETE FROM watchlist_alerts WHERE id = ?", (int(alert_id),))
        return cur.rowcount > 0


def match_and_log_alerts(deal: dict, db_path: Optional[Path] = None) -> List[dict]:
    alerts = list_alerts(db_path=db_path)
    triggered = []
    for a in alerts:
        if a["store"] != "ALL" and a["store"].lower() != deal["store"].lower():
            continue
        if a["category"] != "ALL" and a["category"].lower() != deal["category"].lower():
            continue
        if a["only_verified"] and deal["verdict"] != "VERIFIED_LOOT":
            continue
        if a["max_price"] is not None and deal["current_price"] > a["max_price"]:
            continue
        if deal["true_drop_pct"] < a["min_true_drop_pct"]:
            continue

        msg = (
            f"[{a['label']}] {deal['store']}: {deal['title']} dropped to "
            f"₹{deal['current_price']:,.0f} ({deal['true_drop_pct']:.1f}% below median!)"
        )
        ts = utc_now()
        with get_conn(db_path) as conn:
            cur = conn.execute(
                "INSERT INTO triggered_alerts (alert_id, deal_id, message, created_at) VALUES (?, ?, ?, ?)",
                (a["id"], deal["id"], msg, ts),
            )
            tid = int(cur.lastrowid)
        triggered.append({"id": tid, "alert_id": a["id"], "deal_id": deal["id"], "message": msg, "created_at": ts})
    return triggered


def list_triggered_alerts(limit: int = 20, db_path: Optional[Path] = None) -> List[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM triggered_alerts ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [dict(r) for r in rows]


def get_stats(db_path: Optional[Path] = None) -> dict:
    with get_conn(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
        verified = conn.execute("SELECT COUNT(*) FROM deals WHERE verdict='VERIFIED_LOOT' AND is_expired=0").fetchone()[0]
        fake_blocked = conn.execute("SELECT COUNT(*) FROM deals WHERE verdict='FAKE_MRP'").fetchone()[0]
        expired = conn.execute("SELECT COUNT(*) FROM deals WHERE is_expired=1").fetchone()[0]
        alerts_active = conn.execute("SELECT COUNT(*) FROM watchlist_alerts").fetchone()[0]
    return {
        "total_deals_scanned": int(total),
        "active_verified_loots": int(verified),
        "fake_mrp_blocked": int(fake_blocked),
        "expired_deals_hidden": int(expired),
        "active_watchlists": int(alerts_active),
    }


def deal_exists_by_sku(sku: str, db_path: Optional[Path] = None) -> bool:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT 1 FROM deals WHERE sku = ? LIMIT 1", (sku,)).fetchone()
    return row is not None
