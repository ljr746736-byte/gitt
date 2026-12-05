import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_orchestrator as agent, team_contract
from native_host import Device

SAMPLE = Path(__file__).resolve().parents[2] / "TEAM-EXAMPLE.json"


class TeamReconciliation(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads(SAMPLE.read_text(encoding="utf-8"))
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent, "DB_PATH", Path(temp) / "db"))
        self.device = Device(temp, "")
        self.addCleanup(setattr, agent.gpt, "settings", self.device.original_settings)
        self.addCleanup(self.device.guest.stop)
        self.sid = None

    def turn(self, action="message", text="", **extra):
        result = self.device.handle("/api/agent/message", dict(session_id=self.sid, action=action, message=text, extra=extra))
        self.sid = result["session_id"]
        return result

    def ingest(self, choice=None):
        return self.turn("contract", payload=self.payload, confirmed=True, cost_choice=choice)

    def test_conflict_must_be_acknowledged(self):
        draft = team_contract.preview(self.payload)
        self.assertEqual(draft["cost_basis"]["itemized"],88)
        self.assertEqual(draft["cost_basis"]["stated"],90)
        with self.assertRaisesRegex(ValueError,"成本"):
            self.ingest()

    def test_saved_choice_skip_and_fee_correction(self):
        answer = self.ingest("defer")
        self.assertIn("97.22", answer["reply"])
        self.assertIn("95.22", answer["reply"])
        self.assertIsNone(answer["report"]["recommendation"]["price"])
        self.assertFalse(answer["report"]["simulation"]["candidate_results"])
        self.assertIn("95.22", self.turn(text="按整件总额算")["reply"])
        self.assertIn("93.33", self.turn(text="抽成从2%改成3%，再算一次")["reply"])
        self.assertEqual(self.turn("resume")["report"]["cost_basis"]["choice"], "stated")
        self.assertNotIn("quantity",self.turn("resume")["state"]["product"])

    def test_basis_reuse_requires_unchanged_evidence(self):
        self.ingest("itemized")
        self.assertIn("97.22",self.ingest()["reply"])
        self.payload["Product"]["stated_unit_variable_cost_yuan"]=92
        with self.assertRaisesRegex(ValueError,"成本"):
            self.ingest()
        self.assertEqual(self.turn("resume")["report"]["cost_basis"]["stated"],90)

    def test_export_agrees_and_preserves_provenance_and_history(self):
        historical = {"price_yuan":179,"contribution_per_piece_yuan":87}
        self.payload["TrialPlan"]["adopted_history"]=[historical]
        self.ingest("stated")
        self.turn(text="抽成改成3%，先算")
        clean=self.device.handle("/api/team/export",{"session_id":self.sid})
        p=clean["Product"]
        self.assertEqual(p["stated_unit_variable_cost_yuan"],90)
        self.assertEqual(p["purchase_per_piece_yuan"]+p["other_variable_cost_per_piece_yuan"],90)
        self.assertEqual(p["fee_rate_pct"],3)
        self.assertEqual(clean["cost_reconciliation"]["original_other_yuan"],3)
        self.assertEqual(clean["MarketQuote"][0]["source_name"],"测试店 A")
        self.assertEqual(clean["MarketQuote"][1]["conditions"],"需会员")
        self.assertIsNone(clean["competition_scenario"].get("stock"))
        self.assertNotIn("rows",clean["competition_scenario"])
        self.assertEqual(clean["TrialPlan"]["adopted_history"],[historical])
        self.assertEqual(clean["TrialPlan"]["custom"]["contribution_per_piece_yuan"],93.33)
        self.assertTrue(clean["Product"]["is_simulated"])

    def test_quote_details_in_conversation(self):
        self.ingest("itemized")
        reply=self.turn(text="导入的两家报价分别多少，有什么条件？")["reply"]
        for part in ("测试店 A","199","测试店 B","169","需会员","2026-12-05","模拟"):
            self.assertIn(part,reply)

    def test_incomplete_components_and_explicit_zero_total(self):
        p=self.payload["Product"]
        p["purchase_per_piece_yuan"]=None
        p["other_variable_cost_per_piece_yuan"]=None
        p["stated_unit_variable_cost_yuan"]=0
        out=self.ingest()
        self.assertIn("185.22",out["reply"])
        self.assertIsNone(out["state"]["product"].get("unit_cost"))

    def test_source_change_reopens_cost_check(self):
        self.ingest("stated")
        out=self.turn(text="进价从85元改成86元，其他不变，先帮我算")
        self.assertEqual(out["report"]["cost_basis"]["choice"],"defer")
        self.assertEqual(out["report"]["cost_basis"]["itemized"],89)
        with self.assertRaisesRegex(ValueError,"成本"):
            self.device.handle("/api/team/export",{"session_id":self.sid})

    def test_chat_price_replaces_previous_candidate(self):
        self.ingest("stated")
        out=self.turn(text="卖199元，每件剩多少？")
        self.assertEqual(out["state"]["product"]["candidate_prices"],[199])
        self.assertIn("105.02",out["reply"])

    def test_zero_on_hand_and_past_sales_survive_handoff(self):
        self.payload["Product"]["current_inventory"]=0
        self.payload["SalesObservation"]=[dict(units_sold=1,actual_unit_price_yuan=189,discount_total_yuan=0,
            refund_total_yuan=0,net_revenue_yuan=189,variable_cost_total_yuan=93.78,recorded_fee_rate_pct=2)]
        self.ingest("stated")
        self.turn(text="抽成从2%改成3%，再算一次")
        exported=self.device.handle("/api/team/export",{"session_id":self.sid})
        self.assertEqual(exported["competition_scenario"]["stock"],0)
        self.assertEqual(exported["SalesObservation"][0]["variable_cost_total_yuan"],93.78)
        self.assertEqual(exported["SalesObservation"][0]["recorded_fee_rate_pct"],2)
