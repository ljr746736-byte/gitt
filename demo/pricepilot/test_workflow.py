import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import calculate, market_evidence
from explain import explain
from workflow import run


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.market = market_evidence()

    def test_offer_match_dedup_and_provenance(self):
        self.assertEqual([2100, 2700], [r["listed_cents"] for r in self.market["rows"]])
        self.assertTrue(all(r["url"] and r["as_of"] and r["simulated"] for r in self.market["rows"]))

    def test_cold_start(self):
        plan = calculate("cold", self.market)
        self.assertEqual([1900, 2900], plan["trial_range_cents"])
        self.assertEqual({"1900": 700, "2900": 1700}, plan["unit_contribution_cents"])
        self.assertIsNone(plan["elasticity"])
        self.assertIsNone(plan["proposed_cents"])

    def test_source_failure(self):
        for failure in ["timeout", "429"]:
            market = market_evidence(failure)
            self.assertEqual({"source_status": failure, "rows": []}, market)
            self.assertEqual(0, calculate("cold", market)["comparable_offers"])

    def test_review_profit_per_equal_exposure_and_guardrails(self):
        p = calculate("review", self.market)
        self.assertEqual([5600, 8500], p["total_contribution_cents"])
        self.assertEqual(2100, p["proposed_cents"])
        for case, stock in [("sparse", 30), ("cooldown", 30), ("review", 4)]:
            self.assertIsNone(calculate(case, self.market, stock=stock)["proposed_cents"])

    def test_cost_and_stock(self):
        for cost, stock in [(3000, 30), (1200, 0)]:
            self.assertEqual("blocked", calculate("cold", self.market, cost, stock)["basis"])
        self.assertEqual([2900], calculate("cold", self.market, 1900)["candidate_cents"])
        with self.assertRaises(ValueError):
            calculate("cold", self.market, -1)

    def test_tool_and_structured_reply(self):
        p = calculate("cold", self.market)
        result = explain(p, "mock")
        self.assertEqual(("mock_validated", 1), (result["status"], result["tool_reads"]))
        for failure in ["badtool", "badjson", "model429"]:
            with self.subTest(failure=failure):
                self.assertTrue(explain(p, failure)["status"].startswith("fallback_"))

    def test_live_missing_keys(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual("fallback_missing_config", explain(calculate("cold", self.market), "live")["status"])

    def test_persistent_approval(self):
        with tempfile.TemporaryDirectory() as folder:
            db = str(Path(folder) / "state.sqlite")
            start = {"case": "review", "model": "mock", "cost": 1200,
                     "source": "fixture", "stock": 30}
            for decision in ["accept", "reject"]:
                self.assertEqual("awaiting_approval", run(db, decision, start)["status"])
                self.assertIsNone(run(db, decision)["decision"])
                self.assertEqual(decision, run(db, decision, decision=decision)["decision"])
                self.assertFalse(run(db, decision, decision=decision)["shop_price_written"])
                with self.assertRaises(ValueError):
                    run(db, decision, decision={"accept": "reject", "reject": "accept"}[decision])
                with self.assertRaises(ValueError):
                    run(db, decision, start)
