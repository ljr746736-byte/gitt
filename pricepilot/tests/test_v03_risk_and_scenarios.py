import unittest
from backend.pricing_risks import assess_pricing_risks
from backend.price_scenarios import simulate_price_scenarios


class PricingRiskTests(unittest.TestCase):
    def test_flags_competitor_cost_and_stale_quote_risks(self):
        result = assess_pricing_risks({
            "competitor_price_change_pct": -18,
            "oldest_quote_age_days": 45,
            "unit_cost_change_pct": 12,
            "unverified_quote_share_pct": 60,
        })
        kinds = {r["risk_type"] for r in result["risks"]}
        self.assertIn("competition_price_drop", kinds)
        self.assertIn("stale_market_quotes", kinds)
        self.assertIn("cost_increase", kinds)
        self.assertIn("weak_quote_match", kinds)
        self.assertEqual(result["overall_risk"], "high")
        self.assertFalse(result["auto_execute"])

    def test_missing_inputs_remain_unknown(self):
        result = assess_pricing_risks({})
        self.assertEqual(result["overall_risk"], "no_flag_from_supplied_inputs")
        self.assertEqual(result["input_coverage"]["competition"], "unknown")
        self.assertEqual(result["risk_count"], 0)

    def test_small_observational_sample_flags_causal_limit(self):
        result = assess_pricing_risks({
            "demand_sample_size": 8,
            "randomized_price_test": False,
        })
        kinds = {r["risk_type"] for r in result["risks"]}
        self.assertIn("thin_demand_evidence", kinds)
        self.assertIn("observational_price_data", kinds)


class PriceScenarioTests(unittest.TestCase):
    def payload(self):
        return {
            "product_name": "测试羽绒服",
            "unit_cost": 300,
            "other_variable_cost": 20,
            "fee_rate_pct": 0,
            "fixed_period_cost": 0,
            "reference_price": 599,
            "candidate_prices": [499, 599, 699, 799],
            "inventory_units": 20,
            "scenarios": [
                {"name": "保守", "reference_units": 12, "elasticity": -1.8,
                 "evidence_label": "simulated"},
                {"name": "中性", "reference_units": 18, "elasticity": -1.2,
                 "evidence_label": "simulated"},
                {"name": "乐观", "reference_units": 24, "elasticity": -0.8,
                 "evidence_label": "simulated"},
            ],
        }

    def test_returns_three_explicit_scenarios_per_price(self):
        result = simulate_price_scenarios(self.payload())
        self.assertEqual(len(result["candidate_results"]), 4)
        self.assertEqual(len(result["candidate_results"][0]["scenarios"]), 3)
        self.assertTrue(result["human_approval_required"])
        self.assertFalse(result["auto_execute"])

    def test_price_below_cost_floor_is_not_simulated_as_feasible(self):
        data = self.payload()
        data["candidate_prices"] = [250, 499]
        result = simulate_price_scenarios(data)
        self.assertFalse(result["candidate_results"][0]["feasible"])
        self.assertTrue(result["candidate_results"][1]["feasible"])

    def test_rejects_missing_or_invalid_elasticity(self):
        data = self.payload()
        data["scenarios"][0]["elasticity"] = 0.5
        with self.assertRaises(ValueError):
            simulate_price_scenarios(data)


if __name__ == "__main__":
    unittest.main()
