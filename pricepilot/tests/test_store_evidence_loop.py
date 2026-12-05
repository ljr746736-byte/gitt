import http.cookiejar
import json
import tempfile
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from unittest.mock import patch
from backend import agent_orchestrator as agent, retail_evidence
from native_host import Device


class StoreEvidenceLoop(unittest.TestCase):
    def setUp(self):
        self.folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent,"DB_PATH",Path(self.folder)/"db"))
        self.device=Device(self.folder,"")
        self.addCleanup(setattr,agent.gpt,"settings",self.device.original_settings)
        self.addCleanup(self.device.guest.stop)
        self.sid=self.turn("capture",source="manual",fields={"name":"棉短袖","unit_cost":12,
                    "other_variable_cost":1,"fee_rate_pct":5,"candidate_prices":[19,29]})["session_id"]

    def turn(self, action, **extra):
        return self.device.handle("/api/agent/message",dict(action=action,session_id=getattr(self,"sid",None),extra=extra))

    def poll(self, endpoint, **fields):
        return self.device.handle("/api/poll/"+endpoint,dict(session_id=self.sid,**fields))

    def imported(self):
        return {"currency":"CNY","Product":{"id":"a","name":"棉短袖","purchase_per_piece_yuan":12,"fee_rate_pct":5},
                "MarketQuote":[dict(product_id="a",source="门店 A",listing_price_yuan=29,reviewed_at="今天",match_type="exact",
                                       price_type="public",shipping_yuan=2)],
                "SalesObservation":[dict(product_id="a",units_sold=10,actual_unit_price_yuan=29,discount_total_yuan=20,
                                         refund_total_yuan=29,net_revenue_yuan=241,variable_cost_total_yuan=130)]}

    def test_data_contract_classification_reimport_and_cash(self):
        payload=self.imported()
        for changes in (dict(match_type="similar"),dict(conditions="满3件"),dict(shipping_yuan=None),
                        dict(is_simulated=True),dict(product_id="b"),dict(exclusion_reason="过期")):
            payload["MarketQuote"].append({**payload["MarketQuote"][0],**changes,"listing_price_yuan":5})
        payload["SalesObservation"].append({**payload["SalesObservation"][0],"net_revenue_yuan":260})
        for _ in range(2):
            result=self.turn("contract",confirmed=True,payload=payload)
            self.assertEqual(result["report"]["retail_summary"],{"reference":31,"verified":1,"receipts":241})
            saved=result["state"]["field_evidence"]["imported_retail"]
            self.assertEqual(sum(not q["reason"] for q in saved["quotes"]),1)
            self.assertEqual(saved["sales"][0]["contribution"],111)
            self.assertIn("账目不符",saved["sales"][1]["reason"])
        answer=self.device.handle("/api/agent/message",dict(session_id=self.sid,message="导入的实收是多少？"))
        self.assertIn("241.00",answer["reply"])

    def test_no_cash_imputation_or_duplicate_manual_submission(self):
        record=self.imported()["SalesObservation"][0]
        record.update(source="小票 16")
        request=dict(kind="sale",record=record,entry_id=str(uuid.uuid4()))
        self.turn("shop_record",**request)
        result=self.turn("shop_record",**request)
        self.assertEqual(result["report"]["retail_summary"]["verified"],1)
        record.pop("refund_total_yuan")
        with self.assertRaisesRegex(ValueError,"尚未填写"):
            self.turn("shop_record",**{**request,"entry_id":str(uuid.uuid4())})
        self.assertEqual(self.turn("resume")["report"]["retail_summary"]["receipts"],241)

    def test_insufficient_or_wrong_units_do_not_generate_reference(self):
        payload=self.imported()
        q=payload["MarketQuote"][0]
        q["price_type"]="conditional"
        self.assertIsNone(self.turn("contract",payload=payload,confirmed=True)["report"]["retail_summary"]["reference"])
        q["price_type"]="public"
        payload["Product"]["is_simulated"]=True
        self.sid=None
        self.assertEqual(self.turn("contract",payload=payload,confirmed=True)["report"]["retail_summary"],dict(reference=None,verified=0,receipts=0))

    def test_random_one_price_per_person_duplicate_and_restart(self):
        created=self.poll("create",prices=[19,24,29])["poll"]
        self.assertEqual(len(created["groups"]),3)
        key=created["id"]
        for i in range(6):
            ticket=str(uuid.uuid4())
            ballot=self.poll("next",id=key,ticket=ticket)
            self.assertNotIn("groups",ballot)
            self.assertEqual(ballot,self.poll("next",id=key,ticket=ticket))
            self.poll("vote",id=key,ticket=ticket,yes=True)
            self.poll("vote",id=key,ticket=ticket,yes=True)
            with self.assertRaises(ValueError):
                self.poll("vote",id=key,ticket=ticket,yes=False)
        current=self.poll("current")["poll"]
        self.assertEqual([g["n"] for g in current["groups"]],[2,2,2])
        self.assertTrue(all(g["interval"][1]==100 for g in current["groups"]))
        out=self.device.handle("/api/agent/message",dict(session_id=self.sid,message="问卷结果怎么样？"))
        self.assertIn("2/2",out["reply"]); self.assertNotIn("每百人贡献",out["reply"])
        self.poll("end",id=key)
        with self.assertRaises(ValueError):self.poll("next",id=key,ticket=str(uuid.uuid4()))
        with self.assertRaises(ValueError):self.poll("create",prices=[19,19,29])

    def test_guest_only_web_page_and_vote(self):
        key=self.poll("create",prices=[19,24,29])["poll"]["id"]
        url=self.device.guest.start(key,"127.0.0.1")
        browser=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        with browser.open(url) as response:
            page=response.read().decode()
        self.assertIn("棉短袖",page)
        self.assertEqual(sum(f"卖 {n} 元" in page for n in [19,24,29]),1)
        self.assertNotIn("进价",page)
        for _ in range(2):
            with browser.open(url,data=b"vote=no") as response:
                self.assertIn("已记录",response.read().decode())
        self.assertEqual(sum(g["n"] for g in self.poll("current")["poll"]["groups"]),1)
        with self.assertRaises(urllib.error.HTTPError):
            browser.open(url.split("/s/")[0]+"/api/agent/message")
        self.poll("end",id=key)
        self.assertIsNone(self.device.guest.server)

    def test_competition_baseline_and_unknown_cost(self):
        from backend import shop_competition
        params=dict(reference=29,competitor=29,prices=[19,29],stock=25,
                    groups=[dict(own=10,peer=10,outside=10,half=10)])
        result=self.turn("competition",**params)["report"]["business_answer"]
        self.assertEqual(result["rows"],[dict(price=19,units=15,contribution=75.75),dict(price=29,units=10,contribution=145.5)])
        self.assertTrue(all(r["units"]<=1 for r in shop_competition.evaluate({"name":"测试"},dict(params,stock=1))["rows"]))
        self.assertIsNone(shop_competition.evaluate({"name":"测试"},params)["rows"][0]["contribution"])
        with self.assertRaises(ValueError):
            self.turn("competition",**dict(params,groups=[dict(own=2,peer=1,outside=0,half=2)]))
        self.assertEqual(self.turn("resume")["state"]["field_evidence"]["competition_assumptions"],params)

    def test_legacy_invoice_quantity_keeps_purchase_only(self):
        from backend import dialogue_state, team_contract
        state={"product":{"quantity":12,"_sources":{"quantity":"confirmed_invoice"}},"field_evidence":{}}
        dialogue_state.initialize(state)
        self.assertTrue(team_contract.migrate_purchase_quantity(state))
        self.assertNotIn("quantity",state["product"])
        self.assertEqual(state["field_evidence"]["invoice_quantity"],12)

    def test_original_proof_and_invoice_quantity(self):
        image="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jYTkAAAAASUVORK5CYII="
        d=self.turn("capture",source="invoice",fields={"name":"棉短袖","quantity":20},photo=image,original=True,raw_text="采购20件")
        evidence=d["state"]["field_evidence"]
        self.assertNotIn("quantity",d["state"]["product"])
        self.assertEqual(evidence["invoice_quantity"],20)
        self.assertNotIn(image,json.dumps(d["state"]))
        proof_id=evidence["photos"][0]["id"]
        obj=self.device.handle("/api/intake/proof",dict(session_id=self.sid,id=proof_id))
        self.assertEqual(obj["image"],image)
        with self.assertRaises(ValueError):
            self.device.handle("/api/intake/proof",dict(session_id="other-product",id=proof_id))
