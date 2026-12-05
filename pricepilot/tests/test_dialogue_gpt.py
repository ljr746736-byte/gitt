"""Regression tests for the same public message route used by the standalone UI."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from backend import agent_orchestrator as agent
from backend import gpt_dialogue as gpt

CASE = "我卖短袖，进货价12元，包装和运费2元，平台抽成5%，每件至少留7元，卖19元还是29元？"


def packet(data):
    return io.BytesIO(json.dumps(data).encode())

def tool_return(changes, focus="price", guidance=""):
    args = {"changes":changes,"focus":focus,"guidance":guidance}
    return packet({"status":"completed","model":"test-model-2026","output":[{
        "type":"function_call","name":"evaluate_store_prices","call_id":"call_9","arguments":json.dumps(args)}]})

class Dialogue(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for item in (patch.object(agent,"DB_PATH",Path(temp.name)/"sessions.sqlite3"),
                     patch.dict(os.environ,{"OPENAI_API_KEY":"","LLM_API_KEY":"","OPENAI_BASE_URL":"https://api.openai.com/v1","OPENAI_MODEL":"test-model"})):
            item.start()
            self.addCleanup(item.stop)
        self.sid = None

    def turn(self, text, action="message"):
        response = agent.handle_message(self.sid,text,action)
        self.sid = response["session_id"]
        return response

    def test_cold_start_without_gpt_or_demand_data(self):
        r = self.turn(CASE)
        self.assertEqual(r["mode"], "rules")
        self.assertEqual(r["report"]["recommendation"]["price"],29)
        sim = r["report"]["simulation"]
        self.assertEqual(sim["price_floor"],22.11)
        self.assertEqual([row["unit_contribution"] for row in sim["candidate_results"]],[4.05,13.55])
        self.assertFalse(r["report"]["auto_execute"])

    def test_follow_up_resume_and_new_session(self):
        self.turn(CASE)
        r = self.turn("每件只留4元，优先成交。")
        self.assertEqual(r["report"]["recommendation"]["price"],19)
        self.assertEqual(r["state"]["product"]["unit_cost"],12)
        restored = self.turn("", "resume")
        self.assertEqual(restored["state"]["history"],r["state"]["history"])
        old = self.sid
        new = self.turn("", "reset")
        self.assertNotEqual(self.sid,old)
        self.assertFalse(new["ready"])
        self.assertEqual(new["state"]["history"],[])
        self.assertEqual(len(agent.load_session(old)["history"]),4)

    def test_changed_packing_preserves_purchase_cost(self):
        self.turn(CASE)
        r=self.turn("其他成本3元")
        self.assertEqual(r["state"]["product"]["unit_cost"],12)
        self.assertEqual(r["state"]["product"]["other_variable_cost"],3)
        r=self.turn("包装2元，运费3元")
        self.assertEqual(r["state"]["product"]["other_variable_cost"],5)

    def test_asks_for_unknown_and_accepts_zero(self):
        r=self.turn("我卖短袖，进货价12元")
        self.assertFalse(r["ready"])
        self.assertNotIn("fee_rate_pct",r["state"]["product"])
        r=self.turn("暂时未知")
        self.assertIn("other_variable_cost",r["state"]["product"]["unknown_fields"])
        self.assertEqual(r["state"]["pending"][0],"fee_rate_pct")
        self.turn("0%")
        self.turn("每件至少留7元")
        r=self.turn("没有其他成本")
        self.assertEqual(r["report"]["recommendation"]["price"],19)
        self.assertEqual(r["state"]["product"]["fee_rate_pct"],0)

    def test_inventory_with_simulated_evidence(self):
        r=self.turn("库存20件，"+CASE)
        rows=r["report"]["simulation"]["candidate_results"]
        self.assertEqual(rows[-1]["scenarios"][0]["evidence_label"],"simulated")
        self.assertEqual(r["report"]["recommendation"]["price"],29)

    def test_what_if_single_new_price_keeps_prior_facts(self):
        self.turn(CASE)
        r=self.turn("如果卖25元呢？")
        self.assertEqual(r["state"]["product"]["candidate_prices"],[25])
        self.assertEqual(r["report"]["recommendation"]["price"],25)
        self.assertEqual(r["report"]["simulation"]["candidate_results"][0]["unit_contribution"],9.75)

    def test_no_feasible_price(self):
        self.turn(CASE)
        r=self.turn("每件至少留30元")
        self.assertIsNone(r["report"]["recommendation"]["price"])

    def test_zero_target_no_candidate(self):
        r=self.turn("我卖短袖，进货价12元，没有其他成本，平台抽成0%，每件至少留0元")
        self.assertEqual(r["report"]["recommendation"]["price"],13)

    def test_responses_protocol_returns_verified_model_and_uses_local_calculation(self):
        self.turn(CASE)
        os.environ["OPENAI_API_KEY"]="test-credential"
        changes=[{"field":"min_unit_contribution","value":"4","quote":"留出4元"}]
        with patch.object(gpt,"urlopen",return_value=tool_return(changes)) as post:
            r=self.turn("改成留出4元，优先成交。")
        self.assertEqual(r["mode"],"gpt")
        self.assertIn("test-model-2026",r["model_status"])
        self.assertEqual(r["report"]["recommendation"]["price"],19)
        self.assertIn("19 元",r["reply"])
        req=post.call_args.args[0]
        self.assertEqual(req.full_url,"https://api.openai.com/v1/responses")
        self.assertEqual(req.get_header("Authorization"),"Bearer test-credential")
        body=json.loads(req.data)
        self.assertTrue(any(m.get("content")==CASE for m in body["input"]))
        self.assertEqual(body["tool_choice"]["name"],"evaluate_store_prices")
        self.assertFalse(body["store"])
        self.assertNotIn("test-credential",json.dumps(r))

    def test_unquoted_model_value_never_changes_shop_cost(self):
        self.turn(CASE)
        os.environ["OPENAI_API_KEY"]="test-credential"
        changes=[{"field":"unit_cost","value":"1","quote":"成本12元"},{"field":"fee_rate_pct","value":"0","quote":"为什么"}]
        with patch.object(gpt,"urlopen",return_value=tool_return(changes)):
            r=self.turn("为什么？我之前的成本12元。")
        self.assertEqual(r["state"]["product"]["unit_cost"],12)
        self.assertEqual(r["state"]["product"]["fee_rate_pct"],5)

    def test_provider_outage_and_bad_tool_return_show_reason(self):
        os.environ["OPENAI_API_KEY"]="test-credential"
        with patch.object(gpt,"urlopen",side_effect=HTTPError("https://example.invalid",429,"limit",{},None)):
            r=self.turn(CASE)
        self.assertEqual(r["mode"],"rules")
        self.assertIn("429",r["model_status"])
        self.assertTrue(r["ready"])
        with patch.object(gpt,"urlopen",return_value=packet({"content":"无工具调用"})):
            r=self.turn("为什么？")
        self.assertIn("未按约定",r["model_status"])

    def test_model_cannot_replace_arithmetic_with_unverified_prose(self):
        os.environ["OPENAI_API_KEY"]="test-credential"
        with patch.object(gpt,"urlopen",return_value=tool_return([], "method","建议试卖19元，每件能留下20元。")):
            r=self.turn(CASE)
        self.assertEqual(r["mode"],"gpt")
        self.assertNotIn("留下20元",r["reply"])
        self.assertIn("29 元每件留下 13.55 元",r["reply"])

    def test_coupon_clarification_settlement_and_removal(self):
        self.turn(CASE)
        r=self.turn("只看39元，每单用10元店铺券")
        self.assertIsNone(r["report"])
        self.assertIn("承担",r["reply"])
        r=self.turn("商家全额承担，按券后实付抽成")
        self.assertEqual(r["report"]["simulation"]["candidate_results"][0]["unit_contribution"],13.55)
        r=self.turn("没有优惠券")
        self.assertEqual(r["report"]["simulation"]["candidate_results"][0]["unit_contribution"],23.05)

    def test_feedback_stays_with_original_turn_after_resume(self):
        self.turn(CASE)
        r=agent.handle_message(self.sid,"","feedback",{"turn":1,"rating":"missed"})
        self.assertEqual(len(r["state"]["history"]),2)
        self.assertEqual(self.turn("","resume")["state"]["history"][1]["feedback"],"missed")
        with self.assertRaises(ValueError):
            agent.handle_message(self.sid,"","feedback",{"turn":0,"rating":"helpful"})

    def test_foreign_currency_waits_for_owner_rate(self):
        r=self.turn("短袖进货价60元，包装和运费6元，平台抽成10%，每件至少留10元。卖19美元还是29美元？")
        self.assertFalse(r["ready"])
        r=self.turn("汇率 7.2")
        self.assertEqual(r["state"]["product"]["candidate_prices"],[136.8,208.8])
        self.assertIn("人民币",r["reply"])

    def test_invalid_fee_blocks_prior_price_until_corrected(self):
        self.turn(CASE)
        self.assertFalse(self.turn("平台抽成改为105%")["ready"])
        self.assertEqual(self.turn("6%")["state"]["product"]["fee_rate_pct"],6)

    def test_rent_uses_actual_price_even_without_a_product_name_or_goal(self):
        r=self.turn("进货价30元，包装和运费3元，抽成5%，只看59元。每月房租4610元，卖几件？")
        self.assertIn("200 件",r["reply"])

    def test_batch_material_allocates_over_expected_units_sold(self):
        r=self.turn("我做面包。做100个，每个原料3元，只能卖80个，剩下报损。每个卖掉才用包装0.50元，不抽成，每个至少留下1元。卖5元还是6元？")
        self.assertEqual(r["report"]["recommendation"]["price"],6)
        self.assertEqual(r["state"]["product"]["unit_cost"],3.75)
        self.assertIn("1.75 元",r["reply"])

    def test_rejects_wrong_endpoint_and_invalid_payload(self):
        os.environ["OPENAI_API_KEY"]="test-credential"
        os.environ["OPENAI_BASE_URL"]="http://example.invalid"
        with patch.object(gpt,"urlopen") as post:
            self.assertIn("HTTPS",self.turn(CASE)["model_status"])
            post.assert_not_called()
        for text,action in [("","message"),("a"*6001,"message"),("hello","invalid")]:
            with self.assertRaises(ValueError):
                self.turn(text,action)

if __name__=="__main__":
    unittest.main()
