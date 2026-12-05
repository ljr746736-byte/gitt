import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import agent_orchestrator as agent

OPEN = "我开服装店，短袖进货价12元，卖19元还是29元？"
STEPS = ("我不知道","就按默认值","这个不是我希望决定的","先分析，缺失数据以后再补。")

class FieldWorkflow(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.object(agent,"DB_PATH",Path(directory.name)/"sessions.db"))
        self.enterContext(patch.object(agent.gpt,"settings",return_value=("","offline","https://api.openai.com/v1")))
        self.sid=None

    def say(self,text,action="message"):
        result=agent.handle_message(self.sid,text,action)
        self.sid=result["session_id"]
        return result

    def test_four_replies_never_repeat_and_produce_a_report(self):
        for text in (OPEN, *STEPS):
            result=self.say(text)
        state=result["state"]
        asked=[h["question_field"] for h in state["history"] if h["role"]=="assistant" and h.get("question_field")]
        self.assertEqual(asked,["other_variable_cost","fee_rate_pct","min_unit_contribution","fixed_cost_per_unit"])
        self.assertIsNone(state["active_field"])
        params=result["report"]["parameters"]
        self.assertEqual((params["fee_rate_pct"]["status"],params["fee_rate_pct"]["value"]),("defaulted",5))
        self.assertEqual(params["min_unit_contribution"]["reason"],"skipped")
        self.assertEqual(params["fixed_cost_per_unit"]["reason"],"skipped")
        self.assertIsNone(params["other_variable_cost"]["value"])
        self.assertNotIn("fee_rate_pct",state["product"])
        self.assertEqual(len(result["report"]["assumptions"]),1)
        amounts=[r["expression"] for r in result["report"]["sensitivity"]]
        self.assertEqual(amounts,["6.05 元 − 逐件附加费用","15.55 元 − 逐件附加费用"])
        self.assertTrue(all(r["unit_contribution"] is None for r in result["report"]["sensitivity"]))
        self.assertNotIn("？",result["reply"])
        for _ in range(2):
            self.assertIsNone(self.say("","analyze")["state"]["active_field"])

    def test_unlabelled_dispositions_bind_to_last_question_only(self):
        for word,status in [("我没有概念","unknown"),("暂时未知","unknown"),("这个不重要","unknown"),
                            ("暂时跳过","unknown"),("这里不适用","not_applicable"),("采用缺省值","defaulted")]:
            with self.subTest(word=word):
                self.sid=None
                self.say(OPEN)
                result=self.say(word)
                self.assertEqual(result["state"]["field_states"]["other_variable_cost"]["status"],status)
                self.assertEqual(result["state"]["active_field"],"fee_rate_pct")
                self.assertNotIn("每件包装、运费等附加费用合计多少元？",result["reply"])
                self.assertEqual(result["state"]["product"]["name"],"短袖")

    def test_missing_fee_is_not_an_accepted_default(self):
        result=self.say("短袖进货价12元，包装和运费2元，卖19元还是29元。你先帮我测算。")
        report=result["report"]
        self.assertEqual(report["kind"],"conditional")
        self.assertEqual(report["assumptions"],[])
        self.assertIsNone(report["parameters"]["fee_rate_pct"]["value"])
        self.assertEqual({r["fee_pct"] for r in report["sensitivity"]},{0,5,10})
        self.assertTrue(all(r["illustrative"] for r in report["sensitivity"]))
        self.assertIsNone(report["recommendation"]["price"])
        self.assertIsNone(result["state"]["active_field"])

    def test_not_applicable_and_fixed_allocation(self):
        r=self.say("短袖进货价12元，包装和运费2元，渠道抽成不适用，每件至少留3元，卖19元还是29元，每件固定成本分摊2元。")
        self.assertEqual(r["state"]["product"]["unit_cost"],12)
        self.assertEqual(r["report"]["parameters"]["fee_rate_pct"]["status"],"not_applicable")
        self.assertIsNone(r["report"]["parameters"]["fee_rate_pct"]["value"])
        self.assertFalse(r["report"]["assumptions"])
        row=r["report"]["simulation"]["candidate_results"][0]
        self.assertEqual((row["unit_contribution"],row["after_fixed_cost_per_unit"]),(5,3))

    def test_skip_then_correct_and_resume(self):
        for t in (OPEN,*STEPS): self.say(t)
        restored=self.say("","resume")
        self.assertEqual(restored["state"]["field_states"],agent.load_session(self.sid)["field_states"])
        self.assertIsNone(restored["state"]["active_field"])
        result=self.say("刚查到了，包装和运费2元，平台抽成3%，每件至少留7元。")
        for k,n in [("other_variable_cost",2),("fee_rate_pct",3),("min_unit_contribution",7)]:
            self.assertEqual((result["report"]["parameters"][k]["status"],result["report"]["parameters"][k]["value"]),("known",n))
        self.assertEqual(result["report"]["assumptions"],[])
        self.assertEqual(result["report"]["recommendation"]["price"],29)
        self.assertIsNone(result["state"]["active_field"])

    def test_named_decisions_can_differ_in_one_message(self):
        self.say(OPEN)
        r=self.say("抽成就按默认值，最低贡献暂时跳过，固定成本分摊不适用，包装和运费2元，先分析")
        for k,w in [("fee_rate_pct","defaulted"),("fixed_cost_per_unit","not_applicable"),("min_unit_contribution","unknown"),("other_variable_cost","known")]:
            self.assertEqual(r["report"]["parameters"][k]["status"],w)
        self.assertEqual(r["report"]["sensitivity"][1]["unit_contribution"],13.55)
        self.assertIsNone(r["state"]["active_field"])

    def test_known_amount_is_preserved_when_defaulting_the_rest(self):
        self.say("短袖进货价12元，平台抽成3%，卖19元还是29元？")
        r=self.say("其余全部按默认值，先分析")
        self.assertEqual(r["report"]["parameters"]["fee_rate_pct"]["value"],3)
        self.assertEqual(len(r["report"]["assumptions"]),3)
        self.assertEqual(r["report"]["kind"],"calculated")

    def test_refusal_and_question_are_not_consent(self):
        self.say("短袖进货价12元，包装和运费2元")
        self.assertEqual(self.say("默认值是多少？")["report"]["assumptions"],[])
        r=self.say("不要采用默认费率，先分析")
        self.assertEqual(r["report"]["parameters"]["fee_rate_pct"]["status"],"unknown")
        self.assertEqual(r["report"]["assumptions"],[])

    def test_default_for_remaining_fields_preserves_prior_skip(self):
        self.say(OPEN)
        self.say("暂时跳过")
        r=self.say("其余按默认值，先分析")
        self.assertEqual(r["report"]["parameters"]["other_variable_cost"]["status"],"unknown")

    def test_model_method_cannot_reask_resolved_question_without_punctuation(self):
        self.say(OPEN)
        self.say("我不知道")
        with patch.object(agent.gpt,"settings",return_value=("fixture","fixture","https://example.invalid")),patch.object(
                agent.gpt,"request_tool",return_value=([],"method","你的包装费是多少","fixture")):
            r=self.say("怎么比较同类商品")
        self.assertNotIn("包装费是多少",r["reply"])
        self.assertIsNone(r["state"]["history"][-1]["question_field"])

    def test_question_about_default_is_not_consent_or_a_new_question(self):
        self.say("短袖进货价12元，包装和运费2元，卖19元还是29元？")
        r=self.say("默认值是多少？")
        self.assertEqual(r["state"]["active_field"],"fee_rate_pct")
        self.assertIsNone(r["state"]["history"][-1]["question_field"])
        self.assertIn("尚未采用",r["reply"])
        self.assertEqual(self.say("就按默认值")["report"]["parameters"]["fee_rate_pct"]["status"],"defaulted")

    def test_named_default_applies_to_named_field_in_preceding_clause(self):
        self.say(OPEN)
        r=self.say("渠道费率我没有概念，就按默认值")
        self.assertEqual(r["report"]["parameters"]["fee_rate_pct"]["status"],"defaulted")
        self.assertEqual(r["report"]["parameters"]["other_variable_cost"]["status"],"pending")

    def test_unit_cost_has_no_automatic_default(self):
        self.say("短袖卖19元还是29元？")
        r=self.say("就按默认值")
        self.assertEqual(r["report"]["parameters"]["unit_cost"]["reason"],"no_default")
        self.assertIsNone(r["report"]["parameters"]["unit_cost"]["value"])
        self.assertTrue(all(v["unit_contribution"] is None for v in r["report"]["sensitivity"]))

    def test_analysis_with_no_facts_produces_only_a_formula(self):
        r=self.say("你先帮我测算")
        self.assertEqual(r["report"]["sensitivity"],[])
        self.assertEqual(r["report"]["assumptions"],[])
        self.assertIsNone(r["report"]["recommendation"]["price"])
        self.assertFalse(r["state"]["pending"])

    def test_skip_fx_and_coupon_question_until_new_evidence(self):
        for start,field in [("短袖卖19美元还是29美元？","usd_rate"),(OPEN+"每单用10元店铺券","coupon.payer")]:
            with self.subTest(field=field):
                self.sid=None
                a=self.say(start)
                self.assertEqual(a["state"]["active_field"],field)
                b=self.say("暂时跳过")
                self.assertIsNone(b["state"]["field_states"][field]["value"])
                self.assertEqual(b["report"]["sensitivity"],[])
                self.assertFalse(self.say("先分析")["state"]["pending"])

    def test_model_cannot_convert_resolved_control_into_a_value_or_repeat_a_question(self):
        self.say(OPEN)
        with patch.object(agent.gpt,"settings",return_value=("fixture","fixture","https://example.invalid")),patch.object(agent.gpt,"request_tool") as cloud:
            self.say("我不知道")
            cloud.assert_not_called()
            cloud.return_value=([{"field":"other_variable_cost","quote":"进价13元","value":"13"}],"clarify","包装多少元？","fixture")
            r=self.say("刚确认进价13元")
            self.assertEqual(r["state"]["field_states"]["other_variable_cost"]["status"],"unknown")
            self.assertNotIn("包装多少元？",r["reply"])

    def test_migrates_legacy_known_and_unknown_and_does_not_repeat_answered_fields(self):
        self.sid="old-session"
        agent.save_session(self.sid,{"product":{"name":"短袖","unit_cost":12,"unknown_fields":["fee_rate_pct"]},
            "history":[{"role":"assistant","text":agent.store.QUESTIONS["other_variable_cost"]}],
            "pending":["other_variable_cost","fee_rate_pct"]})
        self.say("","resume")
        r=self.say("我没有概念")
        self.assertEqual(r["state"]["field_states"]["fee_rate_pct"]["status"],"unknown")
        self.assertEqual(r["state"]["field_states"]["unit_cost"]["status"],"known")
        self.assertEqual(r["state"]["active_field"],"min_unit_contribution")
