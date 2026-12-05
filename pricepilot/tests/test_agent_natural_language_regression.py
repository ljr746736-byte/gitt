import unittest
from backend.agent_orchestrator import _extract, _missing

class AgentNaturalLanguageRegressionTests(unittest.TestCase):
    def test_parses_per_item_packaging_and_shipping_cost(self):
        state={"product":{"name":"羽绒服","unit_cost":300,"quantity":20}}
        p=_extract("每件还有20元包装和运输费用",state)
        self.assertEqual(p["other_variable_cost"],20.0)

    def test_unknown_brand_and_style_are_not_saved_as_literal_values(self):
        p=_extract("没有品牌，厂家款号暂时未知",{"product":{"name":"羽绒服","unit_cost":300,"quantity":20}})
        self.assertNotIn("brand",p)
        self.assertNotIn("style_code",p)
        self.assertIn("brand",p["unknown_fields"])
        self.assertIn("style_code",p["unknown_fields"])
        self.assertNotIn("品牌",str(_missing(p)))

    def test_user_supplied_cost_overwrites_previous_zero(self):
        state={"product":{"name":"羽绒服","unit_cost":300,"quantity":20,"other_variable_cost":0}}
        p=_extract("每件还有20元包装和运输费用",state)
        self.assertEqual(p["other_variable_cost"],20.0)
        self.assertEqual(p["_sources"]["other_variable_cost"],"user_input")

if __name__=="__main__":unittest.main()
