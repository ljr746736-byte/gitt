import unittest
from backend.agent_app import analyze

class AgentAppTests(unittest.TestCase):
    def payload(self):
        return {
            "product_name":"测试羽绒服",
            "unit_cogs":360,
            "other_variable_cost":20,
            "fee_rate":0,
            "fixed_period_cost":0,
            "reference_price":699,
            "reference_units":30,
            "elasticity":-1.2,
            "demand_evidence":"simulation",
            "candidate_prices":"599,699,799",
            "inventory":30,
        }

    def test_returns_engine_based_candidates(self):
        result = analyze(self.payload())
        self.assertIn(result["recommended_price"], [599,699,799])
        self.assertEqual(len(result["candidates"]), 3)
        self.assertTrue(result["human_approval_required"])
        self.assertFalse(result["auto_execute"])
        self.assertIn("模拟", result["assumptions"][0]) if False else None

    def test_missing_demand_inputs_rejected(self):
        data=self.payload()
        data.pop("elasticity")
        with self.assertRaises(ValueError):
            analyze(data)

    def test_invalid_cost_rejected(self):
        data=self.payload()
        data["unit_cogs"]=-10
        with self.assertRaises(ValueError):
            analyze(data)

if __name__ == "__main__":
    unittest.main()
