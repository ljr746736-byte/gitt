import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import agent_orchestrator as agent, capture_scan as scan
from native_host import Device

class FieldEvidenceTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(patch.stopall)
        patch.object(agent,"DB_PATH",Path(folder.name)/"sessions").start()
        self.device=Device(folder.name,"")
        self.addCleanup(setattr,agent.gpt,"settings",self.device.original_settings)
        self.sid=self.turn("resume")["session_id"]

    def turn(self,action,**extra):
        return self.device.handle("/api/agent/message",{"action":action,"session_id":getattr(self,"sid",None),"extra":extra})
    def capture(self,**fields):
        return self.turn("capture",source="manual",fields=fields)
    def economics(self,goal="contribution",**fields):
        return self.capture(**dict({"name":"棉短袖","unit_cost":12,"other_variable_cost":0,"fee_rate_pct":0,
                   "min_unit_contribution":1,"candidate_prices":[19,29],"goal":goal},**fields))
    def measure(self,price,n,yes,method="trial",comparable=True):
        return self.turn("observation",method=method,price=price,n=n,yes=yes,comparable=comparable)

    def test_cost_gate_and_real_transactions(self):
        self.economics()
        self.measure(19,20,12)
        d=self.measure(29,20,3)
        self.assertEqual(d["report"]["recommendation"]["price"],19)
        self.assertEqual([x["trial"]["per_visitor"] for x in d["report"]["field_evidence"]["rows"]],[4.2,2.55])
        d=self.capture(min_unit_contribution=10)
        self.assertEqual(d["report"]["recommendation"]["price"],29)
        self.assertEqual(self.turn("resume")["report"],d["report"])

    def test_survey_and_trial_kept_separate(self):
        self.economics(goal="orders")
        self.measure(19,20,2,"survey")
        s=self.measure(29,20,14,"survey")
        self.assertEqual(s["report"]["recommendation"]["price"],29)
        self.measure(19,10,6)
        s=self.measure(29,10,2)
        self.assertEqual(s["report"]["recommendation"]["price"],19)
        self.assertIsNone(s["report"]["field_evidence"]["rows"][0]["survey"]["per_visitor"])

    def test_unmatched_tie_and_undo(self):
        self.economics()
        self.measure(19,17,17)
        d=self.measure(29,17,7)
        self.assertIsNone(d["report"]["recommendation"]["price"])
        o=d["state"]["field_evidence"]["observations"][1]
        d=self.turn("remove_observation",index=1,at=o["at"])
        self.assertEqual(len(d["state"]["field_evidence"]["observations"]),1)
        d=self.measure(29,17,0,comparable=False)
        self.assertNotIn("按本次实际试卖",d["report"]["recommendation"]["basis"])

    def test_tag_is_not_unit_cost_and_optional_fields_stay_unknown(self):
        d=self.turn("capture",source="tag",fields={"name":"棉短袖","tag_price":59,"candidate_prices":[19,29]})
        self.assertIsNone(d["report"]["parameters"]["unit_cost"]["value"])
        self.assertEqual(d["report"]["field_evidence"]["sources"]["tag_price"]["source"],"吊牌")
        self.assertTrue(all(s["unit_contribution"] is None for s in d["report"]["sensitivity"]))

    def test_quote_median_drives_candidate_and_provenance(self):
        self.capture(name="棉短袖",unit_cost=12,other_variable_cost=0,fee_rate_pct=0,min_unit_contribution=1)
        for i,p in enumerate([25,31]):
            ref={"title":"同面料"+str(i),"source":"示例商店","price":p,"price_type":"页面标价","checked_at":"2026-12-05"}
            stored=self.device.price_history.save("test","棉短袖",[ref])
            d=self.device.handle("/api/market/reference",{"session_id":self.sid,"match":"similar","snapshot_id":stored["id"],"index":0})
        self.assertEqual(d["report"]["recommendation"]["price"],28)
        self.assertEqual(d["report"]["field_evidence"]["benchmarks"][0]["n"],2)
        self.assertNotIn("candidate_prices",d["state"]["product"])

    def test_validation_leaves_state_unchanged(self):
        a=self.economics()
        for op in [lambda:self.measure(19,5,6),lambda:self.measure(19,1.2,1),lambda:self.capture(name="另一件",unit_cost=100),lambda:self.capture(fee_rate_pct=100)]:
            with self.assertRaises(ValueError): op()
        self.assertEqual(self.turn("resume")["state"],a["state"])

    def test_offline_text_respects_document_types_and_lines(self):
        text="品名：纯棉T恤\n款号：AJ-76\n数量：10\n单价：12.50\n合计：125.00\n品名：衬衫\n单价：20"
        rows=scan.text_rows(text,"invoice")
        self.assertEqual([x["unit_cost"] for x in rows],[12.5,20])
        self.assertEqual(rows[0]["style_code"],"AJ-76")
        self.assertEqual(scan.text_rows("品名：短袖\n吊牌价：59","tag"),[{"name":"短袖","tag_price":59}])
        self.assertNotIn("unit_cost",scan.text_rows("品名：短袖\n合计：340","invoice")[0])

    def test_voice_draft_has_no_side_effect(self):
        before=self.turn("resume")["state"]
        d=self.device.handle("/api/intake/voice",{"text":"我卖短袖，进货价12元，卖19元还是29元？"})
        self.assertEqual(d["draft"]["unit_cost"],12)
        self.assertEqual(d["draft"]["candidate_prices"],[19,29])
        self.assertEqual(self.turn("resume")["state"],before)

    def test_vision_contract_multirow_and_no_credentials(self):
        image="data:image/jpeg;base64,"+base64.b64encode(b"\xff\xd8\xfftest").decode()
        args={"image":image,"mode":"cloud","source":"tag"}
        with self.assertRaisesRegex(ValueError,"共享图片识别暂未启用"): scan.scan(args,("","vision","https://api.openai.com/v1"))
        output={"rows":[{"name":"短袖","tag_price":59,"unit_cost":999},{"name":"裤子","tag_price":89}]}
        response={"output":[{"type":"message","content":[{"type":"output_text","text":json.dumps(output)}]}]}
        with patch.object(scan.gpt_dialogue,"urlopen",return_value=io.BytesIO(json.dumps(response).encode())) as call:
            result=scan.scan(args,("example","vision","https://api.openai.com/v1"))
        self.assertEqual(result["rows"],[{"name":"短袖","tag_price":59.0},{"name":"裤子","tag_price":89.0}])
        self.assertFalse(json.loads(call.call_args.args[0].data)["store"])
