import unittest
from backend.agent_orchestrator import _extract, _missing

class ExactClothingSentenceTests(unittest.TestCase):
    def test_full_user_sentence_extracts_costs_and_unknowns(self):
        text="我新进了20件女式羽绒服，进货价300元一件，每件还有20元包装和运输费用，没有品牌，厂家款号暂时未知。"
        p=_extract(text,{})
        self.assertEqual(p["unit_cost"],300.0)
        self.assertEqual(p["quantity"],20)
        self.assertEqual(p["other_variable_cost"],20.0)
        self.assertNotIn("brand",p)
        self.assertNotIn("style_code",p)
        self.assertIn("brand",p["unknown_fields"])
        self.assertIn("style_code",p["unknown_fields"])
        self.assertNotIn("每件进货价",str(_missing(p)))
        self.assertNotIn("其他变动成本",str(_missing(p)))

    def test_legacy_unknown_sentinel_is_cleaned(self):
        p=_extract("继续",{"product":{"name":"羽绒服","unit_cost":300,"quantity":20,"style_code":"暂时未知"}})
        self.assertNotIn("style_code",p)
        self.assertIn("style_code",p["unknown_fields"])

if __name__=="__main__":unittest.main()
