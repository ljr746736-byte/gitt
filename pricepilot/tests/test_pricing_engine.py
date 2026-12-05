import unittest

from backend.pricing_engine import (
    CostStructure, DemandScenario, WTPDemandScenario, PriceConstraints,
    PriceObservation, bayesian_update_demand_grid,
    break_even_price_for_target_units, break_even_units,
    constant_elasticity_demand, derive_price_floor, evaluate_price,
    expected_poisson_sales, generate_price_grid, logistic_wtp_demand,
    optimize_prices, predict_from_posterior, unit_economics, dynamic_price_action,
)


class PricingEngineTests(unittest.TestCase):
    def setUp(self):
        self.costs = CostStructure(
            unit_cogs=6, other_variable_cost_per_unit=2,
            percentage_fee_rate=0.05, fixed_period_cost=100
        )

    def test_unit_economics_and_margins(self):
        r = unit_economics(20, self.costs, expected_sales=10)
        self.assertAlmostEqual(r["unit_contribution"], 11)
        self.assertAlmostEqual(r["gross_margin_pct"], 0.7)
        self.assertAlmostEqual(r["expected_contribution_profit"], 10)

    def test_price_floor_and_break_even(self):
        c = PriceConstraints(min_unit_contribution=5, min_gross_margin=0.5)
        self.assertAlmostEqual(derive_price_floor(self.costs, c), 13.6842, places=4)
        self.assertAlmostEqual(break_even_units(20, self.costs), 100 / 11)
        self.assertAlmostEqual(break_even_price_for_target_units(10, self.costs), 18.9473684, places=5)

    def test_no_break_even_when_contribution_non_positive(self):
        self.assertIsNone(break_even_units(5, self.costs))

    def test_constant_elasticity_and_wtp_demand(self):
        self.assertAlmostEqual(constant_elasticity_demand(40, 20, 50, -1), 25)
        self.assertAlmostEqual(logistic_wtp_demand(20, 100, 20, 0.5), 50)

    def test_inventory_censoring(self):
        no_cap = expected_poisson_sales(10)
        capped = expected_poisson_sales(10, 5)
        self.assertAlmostEqual(no_cap["expected_sales"], 10)
        self.assertLess(capped["expected_sales"], 5)
        self.assertGreater(capped["stockout_probability"], 0.5)
        scenario = DemandScenario("base", 20, 50, -1)
        row = evaluate_price(20, CostStructure(unit_cogs=10), scenario, 20)
        self.assertLessEqual(row["expected_sales"], 20)

    def test_grid_and_base_case_optimization(self):
        self.assertEqual(generate_price_grid(10, 12.5, 1), [10, 11, 12, 12.5])
        scenarios = [
            DemandScenario("conservative", 20, 40, -1.5),
            DemandScenario("base", 20, 50, -1.2),
            DemandScenario("optimistic", 20, 60, -0.8),
        ]
        result = optimize_prices(
            CostStructure(unit_cogs=10), scenarios, [15, 19, 24, 29, 34],
            PriceConstraints(user_min_price=10, max_price=40),
            selection_rule="base_case"
        )
        self.assertIn(result["recommended_price_under_assumptions"], [15, 19, 24, 29, 34])
        self.assertEqual(len(result["candidate_results"]), 5)

    def test_maximin_and_expected_value_rules(self):
        scenarios = [
            DemandScenario("conservative", 24, 35, -1.6),
            DemandScenario("base", 24, 45, -1.2),
            DemandScenario("optimistic", 24, 55, -0.8),
        ]
        costs = CostStructure(6, 1, 0.05, 80)
        prices = [16, 19, 22, 24, 27, 29]
        base = optimize_prices(costs, scenarios, prices, selection_rule="base_case")
        robust = optimize_prices(costs, scenarios, prices, selection_rule="maximin")
        self.assertEqual(base["recommended_price_under_assumptions"], 29)
        self.assertEqual(robust["recommended_price_under_assumptions"], 19)
        with self.assertRaises(ValueError):
            optimize_prices(costs, scenarios, prices, selection_rule="expected_value")

    def test_wtp_scenario_optimizer(self):
        scenarios = [WTPDemandScenario("base", 100, 24, 0.5)]
        result = optimize_prices(CostStructure(10), scenarios, [15, 19, 24, 29])
        self.assertIn(result["recommended_price_under_assumptions"], [15, 19, 24, 29])
        self.assertEqual(result["recommendation_detail"][0]["demand_model"], "logistic_wtp_distribution")

    def test_price_change_guardrail(self):
        scenarios = [DemandScenario("base", 20, 50, -1.2)]
        result = optimize_prices(
            CostStructure(10), scenarios, [15, 18, 20, 22, 25],
            PriceConstraints(current_price=20, max_change_pct=0.1)
        )
        self.assertTrue(all(18 <= r["price"] <= 22 for r in result["candidate_results"]))

    def test_bayesian_posterior_and_stockout_likelihood(self):
        observations = [
            PriceObservation(20, 10, randomized_price_assignment=True),
            PriceObservation(22, 8, randomized_price_assignment=True),
            PriceObservation(18, 12, randomized_price_assignment=True),
            PriceObservation(20, 5, inventory_units=5, stockout=True, randomized_price_assignment=True),
        ]
        posterior = bayesian_update_demand_grid(
            observations, 20, [3, 5, 7, 9, 12], [-2, -1, -0.5, 0]
        )
        self.assertAlmostEqual(sum(x["probability"] for x in posterior["posterior_grid"]), 1.0)
        self.assertEqual(posterior["n_stockout_censored"], 1)
        self.assertEqual(posterior["evidence_type"], "randomized_price_assignment_reported")
        prediction = predict_from_posterior(posterior, 20, inventory_units=15)
        self.assertGreater(prediction["expected_demand"], 0)
        self.assertLessEqual(prediction["expected_sales"], 15)

    def test_observational_data_not_labeled_causal(self):
        observations = [PriceObservation(20, 10), PriceObservation(22, 8)]
        posterior = bayesian_update_demand_grid(observations, 20, [5, 10, 15], [-2, -1, 0])
        self.assertEqual(posterior["evidence_type"], "observational_association_only")
        self.assertIn("does not remove price endogeneity", posterior["causal_warning"])


    def test_dynamic_action_is_bounded_and_requires_approval(self):
        costs = CostStructure(unit_cogs=10)
        constraints = PriceConstraints(current_price=20, max_change_pct=0.1)
        action = dynamic_price_action(20, 22, costs, constraints)
        self.assertEqual(action["action"], "raise")
        self.assertTrue(action["requires_human_approval"])
        self.assertFalse(action["auto_execute"])
        with self.assertRaises(ValueError):
            dynamic_price_action(20, 23, costs, constraints)


if __name__ == "__main__":
    unittest.main()
