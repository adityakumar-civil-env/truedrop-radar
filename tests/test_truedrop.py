"""Automated unit tests for TrueDrop v3.2 (including ADMIN_PASSWORD security checks)."""

import asyncio
import gc
import os
import sys
import unittest
from pathlib import Path

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from affiliate import apply_affiliate_tag
from database import init_db, list_deals, save_deal, vote_deal
from detector import analyze_price_drop
from feed_simulator import build_product_url
from live_fetcher import parse_rss_xml
from notifier import format_loot_message, send_telegram_message
import main


class TestTrueDropV32(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["ADMIN_PASSWORD"] = "secret-admin-pass"
        cls.test_db = ROOT / "data" / "test_truedrop_v32.db"
        if cls.test_db.exists():
            cls.test_db.unlink()
        init_db(cls.test_db)

    @classmethod
    def tearDownClass(cls):
        gc.collect()
        if cls.test_db.exists():
            cls.test_db.unlink()

    def test_admin_routes_block_unauthorized(self):
        with self.assertRaises(HTTPException) as ctx:
            main.api_save_settings(main.SettingsRequest(amazon_tag="hack-21"), x_admin_key="wrong")
        self.assertEqual(ctx.exception.status_code, 401)

        with self.assertRaises(HTTPException) as ctx2:
            main.api_admin_verify(x_admin_key=None)
        self.assertEqual(ctx2.exception.status_code, 401)

    def test_admin_routes_allow_valid_key(self):
        res = main.api_admin_verify(x_admin_key="secret-admin-pass")
        self.assertTrue(res["ok"])
        saved = main.api_save_settings(
            main.SettingsRequest(amazon_tag="aditya-21", telegram_channel_url="https://t.me/truedrop_test"),
            x_admin_key="secret-admin-pass",
        )
        self.assertTrue(saved["saved"])
        pub = main.api_public_config()
        self.assertEqual(pub["telegram_channel_url"], "https://t.me/truedrop_test")
        self.assertNotIn("telegram_bot_token", pub)
        self.assertNotIn("telegram_chat_id", pub)

    def test_affiliate_and_rss_and_telegram(self):
        amz = apply_affiliate_tag("https://www.amazon.in/dp/B08TJ2649W", "Amazon", amazon_tag="aditya-21")
        self.assertIn("tag=aditya-21", amz)
        xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><item>
          <title>Flipkart Deal: Mi Power Bank at Rs. 1199 (MRP Rs. 3999)</title>
          <link>https://www.flipkart.com/mi-20000-mah-33-w-power-bank/p/itm4c5cb9edfd200</link>
        </item></channel></rss>"""
        parsed = parse_rss_xml(xml)
        self.assertEqual(parsed[0]["store"], "Flipkart")
        self.assertEqual(parsed[0]["current_price"], 1199.0)
        msg = format_loot_message({
            "title": "Puma Sneakers", "store": "Myntra", "verdict": "VERIFIED_LOOT",
            "current_price": 1199, "median_price": 2100, "listed_mrp": 4499,
            "true_drop_pct": 42.9, "loot_score": 91, "reason": "Strong drop",
            "url": "https://www.myntra.com/casual-shoes/puma/puma-smashic-brand-logo-printed-casual-sneakers-shoes/21767244/buy",
        })
        self.assertIn("VERIFIED LOOT", msg)
        self.assertFalse(send_telegram_message("test", bot_token="", chat_id="")["sent"])

    def test_detector_and_voting(self):
        hist = [1450, 1500, 1480, 1520, 1490]
        self.assertEqual(analyze_price_drop(1440, 3999, hist)["verdict"], "FAKE_MRP")
        self.assertEqual(analyze_price_drop(799, 3999, hist)["verdict"], "VERIFIED_LOOT")
        d = save_deal(
            {
                "sku": "V32-1", "title": "V32 Keyboard", "store": "Flipkart",
                "category": "Electronics", "url": build_product_url("Flipkart", "V32 Keyboard"),
                "current_price": 1299, "listed_mrp": 4999, "median_price": 2699,
                "mrp_discount_pct": 74.0, "true_drop_pct": 51.9, "robust_z": -5.0,
                "loot_score": 96, "verdict": "VERIFIED_LOOT", "reason": "Test",
                "history_snapshot": [2699, 1299],
            },
            db_path=self.test_db,
        )
        vote_deal(d["id"], "expired", db_path=self.test_db)
        vote_deal(d["id"], "expired", db_path=self.test_db)
        self.assertTrue(vote_deal(d["id"], "expired", db_path=self.test_db)["is_expired"])

    def test_custom_deal_public_allowed(self):
        res = asyncio.run(main.api_add_custom_deal(main.CustomDealRequest(
            title="Sony WH-CH520", store="Amazon", category="Electronics",
            current_price=2499, usual_price=4499, listed_mrp=5990,
        )))
        self.assertEqual(res["deal"]["verdict"], "VERIFIED_LOOT")


    def test_source_type_and_provider_status(self):
        from affiliate_api import get_provider_status
        st = get_provider_status()
        self.assertIn("rss_public", st)
        self.assertIn("amazon_paapi", st)
        self.assertIn("partner_feed", st)
        self.assertFalse(main.AUTO_FEED_ENABLED)


    def test_demo_blocked_from_telegram_and_ssd_fixed(self):
        from notifier import notify_deal_if_loot
        from feed_simulator import CATALOG
        demo_deal = {
            "title": "Demo Item", "store": "Amazon", "verdict": "VERIFIED_LOOT",
            "loot_score": 99, "source_type": "DEMO", "url": "https://www.amazon.in/dp/B08TJ2649W",
            "current_price": 500, "median_price": 2000, "listed_mrp": 4000,
            "true_drop_pct": 75.0, "reason": "Demo",
        }
        res = notify_deal_if_loot(demo_deal, bot_token="fake", chat_id="123")
        self.assertFalse(res["sent"])
        self.assertIn("DEMO", res["reason"])
        ssd = next(x for x in CATALOG if x["sku"] == "AMZ-SSD-02")
        self.assertIn("Samsung 980", ssd["title"])


if __name__ == "__main__":
    unittest.main()
