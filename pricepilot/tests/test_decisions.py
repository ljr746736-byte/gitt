from copy import deepcopy
import unittest
from backend import decisions


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.state={"last_report":{"kind":"calculated","simulation":{"candidate_results":[
            {"price":19,"feasible":False},{"price":29,"feasible":True}]}}}
        self.payload={"report_id":decisions.report_id(self.state["last_report"]),"outcome":"accept","price":29}

    def test_persist_idempotent_and_preserve_previous_decision(self):
        first=decisions.record(self.state,self.payload)
        again=decisions.record(self.state,self.payload)
        self.assertEqual(again["decision_id"],first["decision_id"])
        self.assertEqual(1,len(self.state["decisions"]))
        decisions.record(self.state,{**self.payload,"outcome":"defer","price":None})
        self.assertEqual(2,len(self.state["decisions"]))
        self.assertFalse(first["auto_execute"])
        self.assertNotIn("report_snapshot",decisions.public(again))

    def test_reject_infeasible_stale_and_unknown(self):
        for body in (dict(price=19),dict(price=True),dict(outcome="force"),dict(report_id="old")):
            with self.assertRaises(ValueError):decisions.record(self.state,{**self.payload,**body})
        with self.assertRaises(ValueError):decisions.record({},self.payload)

    def test_partial_report_can_defer_only(self):
        self.state["last_report"]={"kind":"conditional","simulation":{"candidate_results":[]}}
        self.payload["report_id"]=decisions.report_id(self.state["last_report"])
        with self.assertRaises(ValueError):decisions.record(self.state,self.payload)
        result=decisions.record(self.state,{**self.payload,"outcome":"defer","price":None})
        self.assertEqual("defer",result["outcome"])
