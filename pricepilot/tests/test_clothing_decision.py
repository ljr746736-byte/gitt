import unittest
from backend.clothing_decision import analyze_price_ladder, analyze_quotes, validate_product

class ClothingDecisionTests(unittest.TestCase):
    def product(self):
        return {"name":"女式羽绒服","category":"羽绒服","brand":"示例品牌",
                "style_code":"A001","attributes":{"面料":"聚酯纤维（吊牌）"}}

    def tiers(self):
        return [
            {"tier_id":"1","label":"基础款","price":599,"unit_cost":360,"other_cost":20,"differences":"基础面料与基础售后"},
            {"tier_id":"2","label":"品质款","price":699,"unit_cost":410,"other_cost":20,"differences":"面料克重更高，有吊牌凭证"},
            {"tier_id":"3","label":"精品款","price":899,"unit_cost":520,"other_cost":20,"differences":"更高品质材料及真实搭配服务"},
        ]

    def test_ladder_without_survey_does_not_invent_intent(self):
        result=analyze_price_ladder(self.product(),self.tiers())
        self.assertEqual(len(result["tiers"]),3)
        self.assertTrue(all(x["stated_intent_rate"] is None for x in result["tiers"]))
        self.assertTrue(result["human_approval_required"])

    def test_aggregated_survey_is_reported_as_stated_intent(self):
        result=analyze_price_ladder(self.product(),self.tiers(),
            [{"tier_id":"1","respondents":30,"purchase_intent":12},
             {"tier_id":"2","respondents":30,"purchase_intent":18}],
            target_exposure=100)
        self.assertEqual(result["tiers"][0]["stated_intent_rate"],0.4)
        self.assertEqual(result["tiers"][1]["estimated_stated_intenders"],60.0)

    def test_quote_groups_keep_exact_and_similar_separate(self):
        result=analyze_quotes([
            {"price":699,"match_type":"exact","currency":"CNY"},
            {"price":529,"match_type":"similar","currency":"CNY"}])
        self.assertEqual(result["exact_stats"]["median"],699)
        self.assertEqual(result["similar_stats"]["median"],529)

    def test_missing_product_name_rejected(self):
        with self.assertRaises(ValueError):
            validate_product({"name":""})

    def test_missing_tier_difference_rejected(self):
        tiers=self.tiers()
        tiers[0]["differences"]=""
        with self.assertRaises(ValueError):
            analyze_price_ladder(self.product(),tiers)

if __name__=="__main__":
    unittest.main()
