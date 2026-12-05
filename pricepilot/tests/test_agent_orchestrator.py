import unittest
from backend.agent_orchestrator import _extract, _missing, handle_message, DB_PATH

class AgentIntakeTests(unittest.TestCase):
    def test_extracts_product_cost_and_quantity(self):
        p=_extract("我刚进了20件女式羽绒服，拿货价300元一件",{})
        self.assertEqual(p["name"],"羽绒服")
        self.assertEqual(p["unit_cost"],300)
        self.assertEqual(p["quantity"],20)

    def test_asks_only_critical_missing_fields(self):
        p={"name":"羽绒服","unit_cost":300,"quantity":20}
        q=_missing(p)
        self.assertLessEqual(len(q),3)
        self.assertTrue(any("品牌" in x for x in q))

    def test_other_cost_zero_is_explicit(self):
        p=_extract("其他成本0元",{"product":{"name":"羽绒服","unit_cost":300,"quantity":20}})
        self.assertEqual(p["other_variable_cost"],0)

if __name__=="__main__":unittest.main()
