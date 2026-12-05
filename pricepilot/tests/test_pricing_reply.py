import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import agent_orchestrator as agent, gpt_dialogue as gpt

SCREENSHOT = "我开服装店，短袖每件进价12元，想卖19或29元。包装、运费和抽成我都不知道，你先帮我算。"

class StoreConversation(unittest.TestCase):
    def setUp(self):
        self.sid=None
        d=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent,"DB_PATH",Path(d)/"shop.db"))
        self.settings=self.enterContext(patch.object(gpt,"settings",return_value=("","test","https://api.openai.com/v1")))

    def say(self,text):
        r=agent.handle_message(self.sid,text)
        self.sid=r["session_id"]
        return r

    def check_first(self,r):
        self.assertIn("先报 29 元",r["reply"])
        self.assertIn("卖 19 元剩 7 元",r["reply"])
        self.assertIn("卖 29 元剩 17 元",r["reply"])
        self.assertIn("还要从里面扣包装和运费、平台抽成",r["reply"])
        self.assertNotIn("示例抽成",r["reply"])
        self.assertNotIn("已记为未知",r["reply"])
        self.assertIsNone(r["report"]["recommendation"]["price"])
        self.assertEqual(len(r["report"]["sensitivity"]),6)
        self.assertTrue(all(r["report"]["parameters"][k]["value"] is None for k in ("fee_rate_pct","other_variable_cost")))
        self.assertIsNone(r["state"]["active_field"])

    def test_first_question_and_three_followups(self):
        self.check_first(self.say(SCREENSHOT))
        s=self.say("一句话，你让我先报多少？")
        self.assertLess(len(s["reply"]),55)
        self.assertIn("29 元",s["reply"])
        self.assertIn("空间",self.say("凭什么？")["reply"])
        self.assertIn("看到报价的人数",self.say("具体怎么试？")["reply"])
        self.assertIn("19 元这档最多还能扣 7 元",self.say("运费和抽成超过多少就亏？")["reply"])
        corrected=self.say("进价改为15元，其余不变")
        self.assertIn("卖 19 元剩 4 元",corrected["reply"])

    def test_verified_provider_path_uses_same_grounded_reply(self):
        self.settings.return_value=("test","gpt-6.2-sol","https://api.openai.com/v1")
        with patch.object(gpt,"request_tool",return_value=([],"price","","gpt-6.2-sol")):
            r=self.say(SCREENSHOT)
        self.check_first(r)
        self.assertEqual(r["mode"],"gpt")
        self.assertIn("gpt-6.2-sol",r["model_status"])

    def test_uses_actual_price_and_rejects_loss_or_unsupported_target(self):
        r=self.say("防晒衣进价42元，卖39还是49元，包装和抽成都不知道，先帮我算")
        self.assertIn("先报 49 元",r["reply"])
        self.assertNotIn("换一档",r["reply"])
        r=self.say("每件至少留10元，先算")
        self.assertIn("先别",r["reply"])
        self.assertNotIn("先报",r["reply"])
        self.assertIsNone(r["report"]["recommendation"]["price"])

    def test_orders_goal_and_missing_purchase_cost(self):
        r=self.say("短袖进价12元，卖19还是29元，要走量，抽成不知道，你先帮我算")
        self.assertIn("先报 19 元",r["reply"])
        self.sid=None
        r=self.say("短袖想卖19或29元，进价我不知道，你先帮我算")
        self.assertIn("进货价还没确定",r["reply"])
        self.assertNotIn("先报 29",r["reply"])
