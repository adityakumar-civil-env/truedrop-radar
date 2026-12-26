"""Automated unit tests for TrueDrop v3."""

import asyncio
import gc
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from affiliate import apply_affiliate_tag
from database import create_alert, delete_alert, init_db, list_deals, match_and_log_alerts, save_deal, vote_deal
from detector import analyze_price_drop
from feed_simulator import build_product_url
from live_fetcher import parse_rss_xml
from notifier import format_loot_message, send_telegram_message
import main


class TestTrueDropV3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_db = ROOT / "data" / "test_truedrop_v3.db"
        if cls.test_db.exists():
            cls.test_db.unlink()
        init_db(cls.test_db)

    @classmethod
    def tearDownClass(cls):
        gc.collect()
        if cls.test_db.exists():
            cls.test_db.unlink()

    def test_affiliate_tagging(self):
        amz = apply_affiliate_tag("https://www.amazon.in/s?k=ssd", "Amazon", amazon_tag="aditya-21")
        flk = apply_affiliate_tag("https://www.flipkart.com/search?q=mouse", "Flipkart", flipkart_affid="myaff")
        myn = apply_affiliate_tag("https://www.myntra.com/puma-shoes", "Myntra", myntra_utm="truedrop")
        self.assertIn("tag=aditya-21", amz)
        self.assertIn("affid=myaff", flk)
        self.assertIn("utm_source=truedrop", myn)

    def test_rss_xml_parser(self):
        sample_xml = b"""<?xml version="1.0"?>
        <rss version="2.0"><channel><title>Deals</title>
          <item>
            <title>Flipkart Deal: boAt Rockerz 255 at Rs. 799 (MRP Rs. 2990)</title>
            <link>https://www.flipkart.com/search?q=boAt+Rockerz+255</link>
            <description>Limited time price drop</description>
          </item>
        </channel></rss>"""
        parsed = parse_rss_xml(sample_xml, max_items=5)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["store"], "Flipkart")
        self.assertEqual(parsed[0]["current_price"], 799.0)
        self.assertEqual(parsed[0]["listed_mrp"], 2990.0)

    def test_telegram_formatter_and_unconfigured_guard(self):
        deal = {
            "title": "Puma Sneakers", "store": "Myntra", "verdict": "VERIFIED_LOOT",
            "current_price": 1199, "median_price": 2100, "listed_mrp": 4499,
            "true_drop_pct": 42.9, "loot_score": 91, "reason": "Strong drop",
            "url": "https://www.myntra.com/puma-sneakers",
        }
        msg = format_loot_message(deal)
        self.assertIn("VERIFIED LOOT", msg)
        self.assertIn("Puma Sneakers", msg)
        res = send_telegram_message("test", bot_token="", chat_id="")
        self.assertFalse(res["sent"])

    def test_detector_and_direct_links(self):
        self.assertIn("amazon.in/s?k=", build_product_url("Amazon", "Crucial 1TB SSD"))
        hist = [1450, 1500, 1480, 1520, 1490]
        self.assertEqual(analyze_price_drop(1440, 3999, hist)["verdict"], "FAKE_MRP")
        self.assertEqual(analyze_price_drop(799, 3999, hist)["verdict"], "VERIFIED_LOOT")

    def test_crowd_vote_and_search(self):
        d = save_deal(
            {
                "sku": "V3-1", "title": "V3 Mechanical Keyboard", "store": "Flipkart",
                "category": "Electronics", "url": build_product_url("Flipkart", "V3 Mechanical Keyboard"),
                "current_price": 1299, "listed_mrp": 4999, "median_price": 2699,
                "mrp_discount_pct": 74.0, "true_drop_pct": 51.9, "robust_z": -5.0,
                "loot_score": 96, "verdict": "VERIFIED_LOOT", "reason": "Test",
                "history_snapshot": [2699, 1299],
            },
            db_path=self.test_db,
        )
        self.assertEqual(len(list_deals(search="v3 mechanical", db_path=self.test_db)), 1)
        vote_deal(d["id"], "expired", db_path=self.test_db)
        vote_deal(d["id"], "expired", db_path=self.test_db)
        self.assertTrue(vote_deal(d["id"], "expired", db_path=self.test_db)["is_expired"])

    def test_api_custom_deal_and_settings(self):
        main.api_save_settings(main.SettingsRequest(amazon_tag="testtag-21"))
        res = asyncio.run(main.api_add_custom_deal(main.CustomDealRequest(
            title="Sony WH-CH520", store="Amazon", category="Electronics",
            current_price=2499, usual_price=4499, listed_mrp=5990,
        )))
        self.assertIn("tag=testtag-21", res["deal"]["url"])
        self.assertEqual(res["deal"]["verdict"], "VERIFIED_LOOT")


if __name__ == "__main__":
    unittest.main()
