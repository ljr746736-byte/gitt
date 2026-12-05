import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import native_host
from backend import agent_orchestrator, haina
from backend.price_history import cny_amount

PRODUCT = {"error_code": 0, "data": {"rows": [
    {"title": "纯棉短袖", "url": "https://item.example/1", "mall_name": "测试商城",
     "page_price": "24.90", "price": "¥19.9"},
    {"title": "重复的同一链接", "url": "https://item.example/1", "mall_name": "测试商城", "page_price": 24.90},
    {"title": "无价格", "price": "¥19–29"},
]}}
DEAL = {"error_code": "0", "data": {"rows": [
    {"title": "纯棉短袖", "digital_price": "19.90", "page_price": 29, "coupon": "限新客",
     "pubdate": "2026-12-05", "direct_link": "javascript:void(0)"}
]}}
BASIC = {"success": True, "search_result": [{"entity_name": "测试短袖 A123", "brand": "测试品牌"}]}


class HainaContractTests(unittest.TestCase):
    def test_each_documented_request(self):
        for kind, fixture in [("product", PRODUCT), ("deal", DEAL), ("basic", BASIC)]:
            with self.subTest(kind=kind), patch.object(haina, "_open", return_value=io.BytesIO(json.dumps(fixture).encode())) as send:
                rows = haina.lookup("test-only", "纯棉短袖", kind)
                req = send.call_args.args[0]
                self.assertEqual(req.full_url, haina.GATEWAY + haina.PATHS[kind])
                self.assertEqual(req.get_header("X-api-key"), "test-only")
                self.assertNotIn(b"test-only", req.data)
                body = json.loads(req.data)
                if kind == "basic":
                    self.assertEqual(body, {"query": "纯棉短袖"})
                    self.assertNotIn("price", rows[0])
                else:
                    self.assertEqual(body["product_query"], "纯棉短袖")
                    self.assertEqual(body["request_from"], "haina")
                    self.assertTrue(body["question_id"])
                    self.assertEqual(len(rows), 1)
                if kind == "product":
                    self.assertEqual(rows[0]["price"], 24.90)
                if kind == "deal":
                    self.assertEqual((rows[0]["price"],rows[0]["conditions"],rows[0]["url"]), (19.90,"限新客",""))

    def test_failed_or_unparseable_response_is_not_a_market_sample(self):
        with patch.object(haina, "_open", side_effect=HTTPError(haina.GATEWAY, 429, "", {}, None)):
            with self.assertRaisesRegex(haina.HainaError, "限制"):
                haina.lookup("test-only", "测试", "product")
        for bad in [{"error_code": 1}, {}, {"error_code":0,"data":{"rows":None}}]:
            with self.assertRaises(haina.HainaError):
                haina.parse(bad, "product")
        self.assertEqual(haina.parse({"error_code":0, "data":{"rows":[]}}, "product"), [])
        for value in ["$29", "NaN", "Infinity", "¥9-29", "-1", "0", False]:
            self.assertIsNone(cny_amount(value))

    def test_knowledge_base_and_price_report_survive_restart(self):
        with tempfile.TemporaryDirectory() as t, patch.dict("os.environ", {"SMZDM_API_KEY": "", "PRICEPILOT_SERVICE_URL": ""}), \
                patch.object(agent_orchestrator, "DB_PATH", agent_orchestrator.DB_PATH):
            try:
                native_host.start(t, "<head></head>")
                device = native_host._active.device
                device.market_key="local-test-placeholder"
                with patch.object(haina, "_open", return_value=io.BytesIO(json.dumps(PRODUCT).encode())):
                    snapshot = device.handle("/api/market/search", {"kind":"product","query":"短袖"})["snapshot"]
                with patch.object(haina, "lookup", return_value=[]):
                    turn = device.handle("/api/agent/message", {"message":"我卖短袖，进货价12元，包装和运费2元，平台抽成5%，每件至少留7元，卖19元还是29元？"})
                sid = turn["session_id"]
                device.handle("/api/market/reference", {"session_id":sid,"snapshot_id":snapshot["id"],"index":0})
                turn = device.handle("/api/agent/message", {"session_id":sid,"action":"analyze"})
                self.assertIn("高 4.1 元", turn["reply"])
                self.assertEqual(turn["report"]["recommendation"]["price"], 29)
                native_host.stop()
                native_host.start(t, "<head></head>")
                device = native_host._active.device
                self.assertFalse(device.handle("/api/market/status", {})["configured"])
                self.assertEqual(device.handle("/api/market/history", {"query":"短袖"})["snapshots"][0]["offers"][0]["price"],24.90)
                self.assertIn("market_reference", device.handle("/api/agent/message", {"action":"resume"})["state"])
                fresh = device.handle("/api/agent/message", {"action":"reset"})
                self.assertNotIn("market_reference", fresh["state"])
                with sqlite3.connect(Path(t)/"agent_sessions.sqlite3") as db:
                    self.assertNotIn("local-test-placeholder"," ".join(db.iterdump()))
            finally:
                native_host.stop()
