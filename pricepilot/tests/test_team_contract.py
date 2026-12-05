import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_orchestrator, store_dialogue, team_contract
from native_host import Device

EXAMPLE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "example-product.json"


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def test_unit_conversion_and_confirmed_only(self):
        draft = team_contract.preview(self.data)
        self.assertEqual(5, draft["fields"]["fee_rate_pct"])
        self.assertEqual(2, draft["fields"]["other_variable_cost"])
        with self.assertRaises(ValueError):
            team_contract.confirm({}, {}, {"payload": self.data})
        with tempfile.TemporaryDirectory() as folder, patch.object(agent_orchestrator,"DB_PATH",Path(folder)/"sessions.sqlite3"):
            item = Device(folder,"")
            self.addCleanup(setattr, agent_orchestrator.gpt, "settings", item.original_settings)
            saved = item.handle("/api/agent/message", {"action":"contract","extra":{"confirmed":True,"payload":self.data}})
            self.assertTrue(saved["report"]["team_import"]["is_simulated"])
            with patch.object(store_dialogue, "unit_economics", wraps=store_dialogue.unit_economics) as engine:
                result = item.handle("/api/agent/message", {"session_id":saved["session_id"],"action":"capture","extra":{
                    "source":"manual","fields":{"candidate_prices":[19,29],"goal":"contribution","min_unit_contribution":7}}})
                self.assertGreaterEqual(engine.call_count,2)
            self.assertEqual(29,result["report"]["recommendation"]["price"])
            self.assertEqual([4.05,13.55],[r["unit_contribution"] for r in result["report"]["simulation"]["candidate_results"]])
            self.assertFalse(result["report"]["auto_execute"])

    def test_unknown_remains_unknown_and_stale_cost_can_be_cleared(self):
        product,evidence={},{}
        team_contract.confirm(product,evidence,{"payload":self.data,"confirmed":True})
        self.data["CostRecord"][0]["freight_total"] = None
        team_contract.confirm(product,evidence,{"payload":self.data,"confirmed":True})
        self.assertNotIn("other_variable_cost",product)
        self.assertNotIn("other_variable_cost",evidence["sources"])

    def test_native_format_and_multiple_rows(self):
        native = {"Product":{"name":"短袖","purchase_per_piece_yuan":12,"purchase_quantity":20,"fee_rate_pct":5}}
        self.assertEqual(5,team_contract.preview(native)["fields"]["fee_rate_pct"])
        self.assertNotIn("other_variable_cost",team_contract.preview(native)["fields"])
        second = dict(self.data["CostRecord"][0],unit_purchase_cost=10)
        self.data["CostRecord"].append(second)
        self.assertEqual(10,team_contract.preview(self.data,1)["fields"]["unit_cost"])

    def test_invalid_inputs(self):
        for key,value in (("currency","USD"),("quantity_unit","箱"),("fee_rate",5),("product_id","another"),("is_simulated","false"),("unit_purchase_cost","NaN")):
            with self.subTest(key=key),self.assertRaises(ValueError):
                data=copy.deepcopy(self.data);data["CostRecord"][0][key]=value
                team_contract.preview(data)
        for bad in (None,[],{"Product":{"name":[]}},{"Product":{"name":"a"},"CostRecord":[None]}):
            with self.assertRaises(ValueError):team_contract.preview(bad)
        for wrong in (False,-1,99):
            with self.assertRaises(ValueError):team_contract.preview(self.data,wrong)

    def test_no_mixing_evidence_from_two_products(self):
        product,evidence={},{}
        team_contract.confirm(product,evidence,{"payload":self.data,"confirmed":True})
        changed=copy.deepcopy(self.data)
        changed["Product"]["product_id"]=changed["CostRecord"][0]["product_id"]="other"
        with self.assertRaises(ValueError):
            team_contract.confirm(product,evidence,{"payload":changed,"confirmed":True})

    def test_purchase_quantity_is_not_on_hand_and_native_ids_do_not_mix(self):
        native = {"Product":{"id":"s1","name":"短袖","purchase_quantity":20,"purchase_per_piece_yuan":12}}
        draft = team_contract.preview(native)
        self.assertNotIn("quantity",draft["fields"])
        self.assertEqual(draft["trace"]["purchase_quantity"],20)
        self.assertEqual(draft["trace"]["product_id"],"s1")
        product,evidence = {},{}
        team_contract.confirm(product,evidence,{"payload":native,"confirmed":True})
        native["Product"]["id"]="s2"
        with self.assertRaises(ValueError):
            team_contract.confirm(product,evidence,{"payload":native,"confirmed":True})
        self.assertEqual(team_contract.preview(self.data)["fields"]["other_variable_cost"],2)

    def test_legacy_stock_migrates_only_if_imported(self):
        for source in ("confirmed_team","confirmed_manual"):
            state = {"product":{"quantity":20,"_sources":{"quantity":source}},
                     "field_evidence":{"team_import":{"fields":["quantity"]}}}
            from backend import dialogue_state
            dialogue_state.initialize(state)
            migrated=team_contract.migrate_purchase_quantity(state)
            self.assertEqual(migrated,source=="confirmed_team")
            if migrated:
                self.assertNotIn("quantity",state["product"])
                self.assertIsNone(state["field_states"]["quantity"]["value"])
                self.assertEqual(state["field_evidence"]["team_import"]["purchase_quantity"],20)
            else:
                self.assertEqual(state["product"]["quantity"],20)
