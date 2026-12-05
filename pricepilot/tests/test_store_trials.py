import sqlite3
import tempfile
from pathlib import Path
import unittest
import uuid

from native_host import Device
from backend import field_evidence, store_dialogue, gpt_dialogue


class TrialTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=temp.name
        self.original=gpt_dialogue.settings
        self.addCleanup(setattr,gpt_dialogue,"settings",self.original)
        self.device=Device(self.folder,"")

    def save(self,**body):
        return self.device.handle("/api/app-trials/record",{"id":str(uuid.uuid4()),**body})

    def test_declined_does_not_count_as_a_negative_rating(self):
        self.save(outcome="declined",role="店主",again="不愿意",note="正在招呼顾客")
        snapshot=self.save(outcome="tried",role="店员",task="有人协助",again="还没决定",ease="操作困难")
        self.assertEqual((snapshot["invited"],snapshot["tried"],snapshot["declined"]),(2,1,1))
        self.assertEqual(snapshot["again"],{"还没决定":1})
        self.assertEqual(snapshot["ratings"]["ease"],{"操作困难":1})

    def test_retry_and_restart_preserve_one_response(self):
        body={"id":str(uuid.uuid4()),"role":"店主","outcome":"tried","task":"独立完成","again":"愿意","value":"能帮我决定"}
        self.save(**body);self.save(**body)
        result=Device(self.folder,"").handle("/api/app-trials/summary",{})
        self.assertEqual(result["invited"],1)
        with self.assertRaises(ValueError):self.save(**{**body,"again":"不愿意"})

    def test_incomplete_answers_do_not_write(self):
        for body in (dict(role="店主",outcome="tried",again="愿意"),dict(role="店员",outcome="tried",task="未完成",again="愿意",ease="invalid")):
            with self.assertRaises(ValueError): self.save(**body)
        self.assertEqual(self.device.app_trials.summary()["invited"],0)

    def test_customer_reservations_and_store_feedback_do_not_change_sales(self):
        product=dict(name="短袖",fee_rate_pct=0,other_variable_cost=0,min_unit_contribution=1,unit_cost=12,candidate_prices=[19,29],goal="contribution")
        evidence={}
        for price,n,yes,booked in ((19,20,12,3),(19,10,4,None),(29,10,2,0)):
            field_evidence.observation(evidence,dict(method="reservation",price=price,n=n,yes=yes,booked=booked,comparable=True))
        r=store_dialogue.report(product,{})
        baseline=r["recommendation"].copy()
        field_evidence.apply(r,evidence,product)
        a,b=r["field_evidence"]["rows"]
        self.assertEqual(a["reservation"]["yes"],16)
        self.assertEqual((a["reservation"]["n"],a["reservation"]["tracked"],a["reservation"]["booked"]),(30,20,3))
        self.assertEqual(b["reservation"]["booked"],0)
        self.assertIsNone(a["reservation"]["per_visitor"]);self.assertNotIn("trial",a)
        self.assertEqual(r["recommendation"],baseline)
        self.assertEqual(self.device.app_trials.summary()["invited"],0)

    def test_untracked_is_unknown_and_invalid_counts_rejected(self):
        e={};data=dict(method="reservation",price=19,n=10,yes=2)
        for bad in (-1,3,1.5):
            with self.assertRaises(ValueError):field_evidence.observation(e,{**data,"booked":bad})
        field_evidence.observation(e,data)
        self.assertNotIn("booked",e["observations"][0])
        self.assertNotIn("candidate_prices",field_evidence.candidates({},e))

    def test_upgrade_preserves_existing_data(self):
        p=Path(self.folder)/"agent_sessions.sqlite3"
        with sqlite3.connect(p) as db:
            db.execute("CREATE TABLE IF NOT EXISTS old_sample(value INTEGER)")
            db.execute("INSERT INTO old_sample VALUES(19)")
        Device(self.folder,"")
        with sqlite3.connect(p) as db:self.assertEqual(db.execute("SELECT value FROM old_sample").fetchone()[0],19)
