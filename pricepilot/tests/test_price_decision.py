import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_orchestrator as agent, decisions, gpt_dialogue, price_decision, retail_evidence
from backend import field_evidence, team_contract

PRODUCT = dict(name="短袖", unit_cost=12, other_variable_cost=1, fee_rate_pct=5, candidate_prices=[19, 24, 29])
GROUPS = dict(reference=24, competitor=24, prices=[19,24,29], stock=25,
              groups=[dict(own=40,peer=40,outside=20,half=8)])


def observation(price, yes, **updates):
    return dict(dict(price=price, n=400, yes=yes, method="trial", comparable=True, note="同渠道，全程无缺货"), **updates)


def sales_record(day, price, units, store="甲店", **changes):
    return dict(dict(product_id="shirt", store=store, date=f"2026-11-{day:02d}", units_sold=units,
                     actual_unit_price_yuan=price, net_revenue_yuan=price*units, discount_total_yuan=0, refund_total_yuan=0,
                     trial_period=dict(group="下午",availability="full",listed_price_yuan=price,wasted_units=0)), **changes)


class PriceDecisionTests(unittest.TestCase):
    def setUp(self):
        self.evidence = {"observations":[observation(19,120), observation(29,40)]}

    def compare(self, product=None, evidence=None):
        return price_decision.compare(product or PRODUCT, self.evidence if evidence is None else evidence)

    def test_intermediate_price_and_break_even(self):
        result = self.compare()
        self.assertEqual((result["method"],result["trial_price"]), ("calibrated_hcmp",24))
        middle = result["rows"][1]
        self.assertEqual(middle["anchors"], (19,29))
        self.assertEqual((middle["unit"],middle["per100"],middle["per100_contribution"]), (9.8,17.91,175.55))
        self.assertIn("16 件", result["text"])
        self.assertEqual(self.compare({**PRODUCT,"goal":"orders"})["trial_price"],19)

    def test_inventory_changes_winner_and_zero_has_no_sale(self):
        self.assertEqual(self.compare({**PRODUCT,"quantity":5})["trial_price"],29)
        r=self.compare({**PRODUCT,"quantity":0})
        self.assertIsNone(r["trial_price"])
        self.assertTrue(all(x["contribution"] == 0 and not x["eligible"] for x in r["rows"]))

    def test_survey_stockout_and_assumption_are_not_anchors(self):
        for update in (dict(method="survey"), dict(note="下午断货"), dict(note="模拟"), dict(is_simulated=True), dict(stockout=True), dict(comparable=False)):
            ev={"observations":[observation(19,120,**update),observation(29,40)]}
            self.assertIsNone(self.compare(evidence=ev)["trial_price"])
        ev={**self.evidence,"team_import":{"is_simulated":True}}
        self.assertIn("模拟",self.compare(evidence=ev)["text"])
        self.assertIsNone(self.compare(evidence=ev)["trial_price"])
        sparse = {"observations":[observation(19,1,n=3),observation(29,1,n=4)]}
        fit=self.compare({**PRODUCT,"candidate_prices":[19,29]},sparse)
        self.assertEqual(fit["method"],"observed")
        self.assertIsNone(fit["trial_price"])

    def test_no_extrapolation_or_double_count(self):
        ev={**self.evidence,"chat_trial":{"comparable":True,"rows":[[19,400,120],[29,400,40]]}}
        r=self.compare({**PRODUCT,"candidate_prices":[15,19,24,29]},ev)
        self.assertNotIn("per100",r["rows"][0])
        self.assertEqual(r["rows"][1]["visitors"],400)
        self.assertIsNone(r["trial_price"])

    def test_cold_start_well_matched_quote_and_coupon(self):
        def quote(price, kind):
            return retail_evidence.quote(dict(listing_price_yuan=price,shipping_yuan=0,source="同城店",
                       reviewed_at="2026-12-02",price_type=kind,match_type="exact"))
        ev={"imported_retail":{"quotes":[quote(24,"public"),quote(19,"member")]}}
        r=self.compare(evidence=ev)
        self.assertEqual(r["trial_price"],24)
        self.assertNotIn("units",r["rows"][1])
        self.assertIn("含运价参考 24 元",r["text"])
        r=self.compare({**PRODUCT,"coupon":{"amount":1,"basis":"net","merchant":1}})
        self.assertIsNone(r["trial_price"])
        self.assertEqual(self.compare(evidence={})["rows"][0]["required_units"],29)

    def test_competition_routes_to_original_hcmp(self):
        ev={"competition_assumptions":GROUPS}
        r=self.compare(evidence=ev)
        self.assertEqual(r["method"],"hcmp")
        self.assertTrue(all(x["units"]<=25 for x in r["rows"]))
        new=self.compare(evidence={"competition_assumptions":{**GROUPS,"stock":100,"competitor":39}})
        self.assertGreater(new["rows"][1]["units"],r["rows"][1]["units"])
        self.assertIn("客群偏好仍待实测",r["calculation"])

    def test_imported_comparable_periods_and_conflict(self):
        raw=[sales_record(1,19,30),sales_record(2,19,30),sales_record(3,29,10),sales_record(4,29,10)]
        def answer(records):
            retail=retail_evidence.import_records({"SalesObservation":records},"shirt",False)
            return self.compare(evidence={"imported_retail":retail})
        one=answer(raw+[sales_record(5,19,999, trial_period=dict(group="下午",availability="stockout",listed_price_yuan=19,wasted_units=0))])
        self.assertEqual(one["method"],"trial_periods")
        self.assertEqual(one["rows"][0]["units"],30)
        self.assertEqual(one["rows"][1]["anchors"],[19,29])
        self.assertEqual(one["rows"][1]["dates"],["2026-11-01","2026-11-04"])
        self.assertIsNotNone(one["trial_price"])
        conflict=answer(raw+[sales_record(i,19 if i<3 else 29,30,"乙店") for i in range(1,5)])
        self.assertEqual(len(conflict["groups"]),2)
        self.assertIsNone(conflict["trial_price"])
        duplicate=answer(raw+[raw[0]])
        self.assertNotEqual(duplicate["method"],"trial_periods")

    def test_import_preserves_sold_out_stock(self):
        product, evidence={}, {}
        team_contract.confirm(product,evidence,{"payload":{"Product":{"name":"短袖","id":"shirt","current_inventory":0}}, "confirmed":True})
        self.assertEqual(product["quantity"],0)
        with self.assertRaises(ValueError):
            field_evidence.capture({}, {}, {"source":"invoice","fields":{"quantity":0}})

    def test_normal_chat_flow_and_ai_context(self):
        temp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent,"DB_PATH",Path(temp)/"sessions.db"))
        config=self.enterContext(patch.object(gpt_dialogue,"settings",return_value=("","local","")))
        res=agent.handle_message(None,"","capture",{"source":"manual","fields":PRODUCT})
        sid=res["session_id"]
        for obs in self.evidence["observations"]:
            agent.handle_message(sid,"","observation",obs)
        config.return_value=("fixture","test-model","https://example.invalid")
        with patch.object(gpt_dialogue,"request_tool",return_value=([],None,"","test-model")) as model:
            result=agent.handle_message(sid,"综合这些资料，哪个价最合适？")
        self.assertEqual(result["report"]["recommendation"]["price"],24)
        self.assertIn("120/400",str(model.call_args.args[1]))
        self.assertIn("16 件",result["reply"])
        config.return_value=("","local","")
        more=agent.handle_message(sid,"凭什么？")
        self.assertIn("19 元",more["reply"])
        self.assertIn("29 元",more["reply"])
        rerun=agent.handle_message(sid,"","analyze")
        report=rerun["report"]
        self.assertEqual(report["business_answer"]["method"],"calibrated_hcmp")
        saved=decisions.record(rerun["state"],dict(report_id=decisions.report_id(report),price=24,outcome="accept"))
        self.assertFalse(saved["auto_execute"])
