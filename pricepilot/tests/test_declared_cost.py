import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_orchestrator as agent

JEANS = ("商品名称是 Levi’s 505 男式直筒牛仔裤，款号 005050216。"
         "销售规格是腰围 32 英寸、裤内长 30 英寸，按条销售。每条总成本是 128.50 元。")


class DeclaredCostConversation(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent, "DB_PATH", Path(folder) / "shop.db"))
        self.settings = self.enterContext(patch.object(agent.gpt, "settings", return_value=("", "", "")))
        self.sid = None

    def say(self, text):
        result = agent.handle_message(self.sid, text)
        self.sid = result["session_id"]
        return result

    def test_declared_total_is_not_a_purchase_price_even_if_model_extracts_it(self):
        self.settings.return_value = ("test", "test", "https://example.invalid")
        extraction = [{"field": "unit_cost", "value": 128.5, "quote": "每条总成本是 128.50 元"}]
        with patch.object(agent.gpt, "request_tool", return_value=(extraction, "price", "", "deepseek-flash")):
            first = self.say(JEANS)
        self.assertEqual(first["mode"], "gpt")
        self.assertIsNone(first["state"]["product"].get("unit_cost"))
        self.assertEqual(first["state"]["product"]["name"], "Levi’s 505 男式直筒牛仔裤")
        self.assertEqual(first["state"]["product"]["spec"], "腰围 32 英寸、裤内长 30 英寸")
        self.assertIn("128.50 元", first["reply"])
        self.assertIn("哪些费用", first["reply"])
        self.assertFalse(first["report"]["simulation"]["candidate_results"])

    def test_resolve_scope_over_two_turns_and_change_fee(self):
        self.say(JEANS)
        self.assertIn("包装和运费已经算在里面", self.say("已含包装和运费。")["reply"])
        calculation = self.say("平台抽成另算。线下没有抽成，卖 169 元和 199 元，各能留下多少钱？")
        self.assertEqual(calculation["state"]["product"]["declared_unit_total"]["scope"], "before_fee")
        for amount in ("40.5", "70.5"):
            self.assertIn(amount, calculation["reply"])
        corrected = self.say("平台抽成改为5%，其他不变，再算一次。")
        self.assertIn("32.05", corrected["reply"])
        self.assertIn("60.55", corrected["reply"])

    def test_fee_included_needs_total_before_commission(self):
        self.say(JEANS)
        r = self.say("已含包装和运费，也包含平台抽成。卖 169 元和 199 元，能剩多少？")
        self.assertIn("已含平台费", r["reply"])
        r = self.say("抽成前整件成本是 120 元。平台抽成5%，卖169元和199元。")
        self.assertEqual(r["state"]["product"]["unit_cost"], 120)
        self.assertIn("40.55", r["reply"])
        self.assertIn("69.05", r["reply"])

    def test_short_replies_to_clarification(self):
        self.say(JEANS)
        self.say("已经包含包装和运费。")
        r = self.say("也含在里面")
        self.assertIn("已含平台费", r["reply"])
        r = self.say("120 元")
        self.assertEqual(r["state"]["product"]["unit_cost"], 120)
        self.assertEqual(r["state"]["product"]["declared_unit_total"]["scope"], "before_fee")

    def test_packaging_excluded_and_purchase_clarification(self):
        self.say(JEANS)
        self.assertNotEqual(self.say("不含包装和运费，平台抽成另算。")["state"]["product"]["declared_unit_total"]["scope"], "before_fee")
        self.assertIn("declared_unit_total", self.say("不是进货价。")["state"]["product"])
        r = self.say("只是进货价。包装和运费各2元，线下没有抽成。卖169元和199元。")
        self.assertNotIn("declared_unit_total", r["state"]["product"])
        self.assertEqual(r["state"]["product"]["other_variable_cost"], 4)
        self.assertIn("36.5", r["reply"])
        self.assertIn("66.5", r["reply"])

    def test_clear_conditions_and_legacy_conversation(self):
        first = self.say(JEANS)
        state = first["state"]
        state["product"].pop("declared_unit_total")
        agent.store.assign(state["product"], "unit_cost", 128.5, "user_input", JEANS)
        agent.save_session(self.sid, state)
        r = self.say("卖169元和199元，能剩多少？")
        self.assertIn("哪些费用", r["reply"])
        self.assertIsNone(r["state"]["product"].get("unit_cost"))
        r = self.say("假设每条进价 128.50 元，包装和运费都是 0，线下没有抽成。卖 169 元和 199 元，各能留下多少钱？")
        self.assertIn("40.5", r["reply"])
        self.assertIn("70.5", r["reply"])

    def test_batch_total(self):
        r = self.say("进了10条牛仔裤，这批总成本是1285元。")
        self.assertNotIn("declared_unit_total", r["state"]["product"])
        self.assertNotEqual(r["state"]["product"].get("unit_cost"), 1285)
