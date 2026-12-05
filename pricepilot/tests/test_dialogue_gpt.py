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


def packet(message):
    return io.BytesIO(json.dumps({"choices":[{"message":message}]}).encode())


def tool_return(changes):
    return packet({"role":"assistant","content":None,"tool_calls":[{"id":"call_9","type":"function",
        "function":{"name":"evaluate_store_prices","arguments":json.dumps({"changes":changes})}}]})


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

    def test_tool_protocol_passes_history_and_calculation_back_to_model(self):
        self.turn(CASE)
        os.environ["OPENAI_API_KEY"]="test-credential"
        changes=[{"field":"min_unit_contribution","value":"4","quote":"留出4元"}]
        with patch.object(gpt,"urlopen",side_effect=[tool_return(changes),packet({"content":"按这个新条件，可以先试19元。"})]) as post:
            r=self.turn("改成留出4元，优先成交。")
        self.assertEqual(r["mode"],"gpt")
        self.assertEqual(r["report"]["recommendation"]["price"],19)
        self.assertEqual(post.call_count,2)
        first,second=[c.args[0] for c in post.call_args_list]
        self.assertEqual(first.full_url,"https://api.openai.com/v1/chat/completions")
        self.assertEqual(first.get_header("Authorization"),"Bearer test-credential")
        a,b=[json.loads(req.data) for req in (first,second)]
        self.assertTrue(any(m.get("content")==CASE for m in a["messages"]))
        self.assertEqual(a["tool_choice"]["function"]["name"],"evaluate_store_prices")
        t=next(m for m in b["messages"] if m["role"]=="tool")
        self.assertEqual(t["tool_call_id"],"call_9")
        self.assertEqual(json.loads(t["content"])["recommendation"]["price"],19)
        self.assertNotIn("test-credential",json.dumps(r))

    def test_unquoted_model_value_never_changes_shop_cost(self):
        self.turn(CASE)
        os.environ["OPENAI_API_KEY"]="test-credential"
        changes=[{"field":"unit_cost","value":"1","quote":"成本12元"},{"field":"fee_rate_pct","value":"0","quote":"为什么"}]
        with patch.object(gpt,"urlopen",side_effect=[tool_return(changes),packet({"content":"19 元没有达到你的目标。"})]):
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

    def test_second_call_failure_keeps_calculated_result(self):
        os.environ["OPENAI_API_KEY"]="test-credential"
        with patch.object(gpt,"urlopen",side_effect=[tool_return([]),TimeoutError()]):
            r=self.turn(CASE)
        self.assertEqual(r["mode"],"rules")
        self.assertTrue(r["ready"])
        self.assertIn("29",r["reply"])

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
