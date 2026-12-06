import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import agent_orchestrator as agent, gpt_dialogue as gpt

class MerchantDecisions(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent, "DB_PATH", Path(root)/"sessions.sqlite"))
        self.enterContext(patch.object(gpt, "settings", return_value=("", "", "")))
        self.sid = None

    def say(self, words):
        response = agent.handle_message(self.sid, words)
        self.sid = response["session_id"]
        return response

    def opening(self):
        return self.say("我卖短袖，进价12元，包装1元，抽成5%，卖19元或29元，每件剩多少？")

    def threshold(self):
        return self.say("29元一天卖10件，换成19元，要卖几件才能赚回一样多？")

    def test_correct_then_restore(self):
        self.opening()
        self.assertEqual(self.threshold()["report"]["business_answer"]["required_units"],29)
        corrected=self.say("抽成从5%改成8%，其他不变，再算一次。")
        self.assertEqual(corrected["report"]["business_answer"]["required_units"],31)
        self.assertEqual(corrected["state"]["field_states"]["fee_rate_pct"]["value"],8)
        self.assertEqual(agent.handle_message(self.sid,"","resume")["report"],corrected["report"])
        self.assertNotIn("quantity",corrected["state"]["product"])

    def test_correction_and_costs_after_reopen(self):
        self.opening()
        turn=self.say("更正一下，抽成从5%改成8%，其他不变。19元和29元每件各剩多少？")
        self.assertIn("4.48",turn["reply"]);self.assertIn("13.68",turn["reply"])
        self.assertIn("8%",turn["reply"]);self.assertIsNone(turn["state"]["active_field"])
        restored=agent.handle_message(self.sid,"","resume")
        self.assertEqual(restored["report"]["parameters"]["fee_rate_pct"]["value"],8)
        self.assertEqual(self.threshold()["report"]["business_answer"]["required_units"],31)

    def test_revised_purchase_price_is_saved_but_packing_what_if_is_not(self):
        self.opening()
        changed = self.say("进价不是12，是15，其他不变。")
        self.assertIn("11.55", changed["reply"])
        trial = self.say("如果包装涨到2块，其他不变呢？")
        self.assertIn("10.55", trial["reply"])
        restored = agent.handle_message(self.sid, "", "resume")["state"]
        self.assertEqual(restored["product"]["other_variable_cost"], 1)
        self.assertEqual(restored["product"]["unit_cost"], 15)

    def test_adjusts_only_packing_and_keeps_freight(self):
        self.say("短袖进价12元，包装1元，运费3元，抽成5%，卖19元或29元，每件剩多少钱？")
        self.assertIn("10.55", self.say("包装涨到2块，其他不变。")["reply"])
        self.assertIn("9.55", self.say("如果运费涨到4元呢？")["reply"])
        self.assertEqual(self.say("包装降到1元。")["state"]["product"]["other_variable_cost"], 4)

    def test_unsplit_expenses_need_a_new_total(self):
        self.say("短袖进价12元，其他费用6元，抽成5%，卖19元或29元，每件剩多少钱？")
        trial = self.say("如果包装涨到2块呢？")
        self.assertIn("合计多少元", trial["reply"])
        self.assertEqual(trial["state"]["product"]["other_variable_cost"], 6)

    def test_unknown_and_invalid_fee(self):
        self.say("短袖进价12元，包装和抽成我不知道，卖19或29元，先分析。")
        result=self.threshold()["report"]["business_answer"]
        self.assertNotIn("required_units",result);self.assertIn("抽成",result["text"])
        self.opening()
        r=self.say("抽成从5%改成110%，重新算。")
        self.assertNotEqual(r["state"]["field_states"]["fee_rate_pct"]["value"],5)
        self.assertNotIn("required_units",self.threshold()["report"]["business_answer"])

    def test_half_cent_commission_settles_to_cents(self):
        r=self.say("短袖进价12元，包装1元，抽成5%，卖19.90元或29.90元，每件剩多少？")
        self.assertIn("5.90",r["reply"])
        for row in r["report"]["sensitivity"]:
            self.assertIn(row["unit_contribution"], (5.90,15.40))

    def test_invalid_replacement_without_from(self):
        self.opening()
        result=self.say("抽成5%改成110%，其他不变。")
        self.assertIn("invalid_fee",result["state"]["product"])
        self.assertIsNone(result["state"]["field_states"]["fee_rate_pct"]["value"])

    def test_zero_or_negative_contribution(self):
        self.say("短袖进价19元，包装0元，没有抽成，卖19或29元。")
        self.assertIn("卖再多",self.threshold()["reply"])

    def test_payer_what_if_then_confirm(self):
        initial=self.say("短袖进价12元，包装1元，没有抽成。标价29元，顾客用5元券，平台全额补给我。")
        self.assertIn("16.00",initial["reply"])
        revised=self.say("如果改成店里自己承担这5元券，其他都不变，每件还能留多少？")
        self.assertIn("11.00",revised["reply"]);self.assertIn("16.00",revised["reply"])
        self.assertEqual(revised["state"]["product"]["coupon"]["payer"],"platform")
        self.assertEqual(self.say("确定改成店里自己出券。")["state"]["product"]["coupon"]["payer"],"store")

    def test_same_turn_coupon_comparison(self):
        r=self.say("短袖进价12元，包装1元，没有抽成。标价29元，顾客用5元券，平台全补给我。要是改成我自己出呢？")
        self.assertIn("16.00",r["reply"]);self.assertIn("11.00",r["reply"])

    def test_paid_comparison_and_stockout(self):
        self.opening()
        observations="19元档100人进店，成交10件；29元档100人进店，成交5件。"
        r=self.say("同款同渠道，可比时段，"+observations)
        self.assertIn("50.50",r["reply"]);self.assertIn("72.75",r["reply"])
        self.assertIn("可小批复测",r["reply"])
        self.assertIn("先维持",self.say("其中一天缺货，"+observations)["reply"])
        r=self.say("同等条件，"+observations.replace("成交10件","成交20件"))
        self.assertIn("19 元档的每百人贡献较高",r["reply"])
        self.assertIn("19 元档的每百人贡献较高",self.say("明天我到底要改什么？")["reply"])

    def test_different_goals_sparse_records_and_unknown_basket(self):
        self.opening()
        trial="同等条件，19元档100人进店，成交10件；29元档100人进店，成交5件。"
        self.assertIn("19 元档的每百人售出件数", self.say("我想走量。"+trial)["reply"])
        self.assertIn("继续记录", self.say(trial.replace("100人","24人"))["reply"])
        self.assertIn("每人可能买多件", self.say(trial.replace("成交10件","10人付款"))["reply"])

    def test_return_reconciliation_and_follow_up(self):
        self.opening()
        trial = "同等条件，19元档100人进店，成交20件，其中退了12件；29元档100人进店，成交5件。"
        data = self.say(trial)
        for expected in ("净售 8 件", "40.40", "72.75", "未扣退货运费"):
            self.assertIn(expected, data["reply"])
        self.assertEqual(data["report"]["recommendation"]["price"], 29)
        changed = self.say("更正，19元那档共退了2件。")
        self.assertIn("净售 18 件", changed["reply"])
        self.assertEqual(changed["report"]["recommendation"]["price"], 19)
        repeat = self.say("19元那档共退了2件。")
        self.assertEqual(changed["reply"], repeat["reply"])

    def test_already_net_and_reverse_order(self):
        self.opening()
        data = self.say("同等条件，29元档100人进店，成交5件；19元档100人进店，净售出8件（已扣退货12件）。")
        self.assertIn("40.40", data["reply"])
        self.assertEqual(data["report"]["recommendation"]["price"],29)

    def test_unusable_returns_do_not_pick_a_price(self):
        self.opening()
        for note in ("退款12元", "退了21件", "退几件暂时不知道"):
            with self.subTest(note=note):
                data = self.say(f"同等条件，19元档100人进店，成交20件，{note}；29元档100人进店，成交5件。")
                self.assertIsNone(data["report"]["recommendation"]["price"])
                self.assertIn("件数", data["reply"])
        data = self.say("同等条件，19元档100人进店，成交20件；29元档100人进店，成交5件。两档合计退了3件。")
        self.assertIsNone(data["report"]["recommendation"]["price"])

    def test_synthetic_trial_never_ranks_a_real_price(self):
        self.opening()
        data = self.say("这是模拟数据，同等条件，19元档100人进店，成交20件；29元档100人进店，成交5件。")
        self.assertIn("仅作试算", data["reply"])
        self.assertIsNone(data["report"]["recommendation"]["price"])
        self.assertIn("仅作试算",self.say("明天该怎么做？")["reply"])

    def test_fitting_feedback_and_deposits(self):
        r=self.say("我店里短袖进价12元，标29元。昨天10人试穿，2人买，3人说贵，另外5人说尺码不合。明天要降到19元吗？")
        self.assertIn("20%",r["reply"]);self.assertIn("尺码",r["reply"])
        self.assertEqual(r["state"]["product"]["reference_price"],29)
        self.sid=None
        r=self.say("进一批亚麻衬衫，进价42元。问了10位顾客，8人说卖79元会买，只有2人付了订金。我能按8单备货吗？")
        self.assertIn("2 人付了订金",r["reply"]);self.assertNotIn("purchases",r["state"]["product"])

if __name__=="__main__":
    unittest.main()
