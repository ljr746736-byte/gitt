import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_orchestrator as agent, gpt_dialogue as gpt, sales_questions

PROMPTS = (
    "我开服装店，短袖每件进价12元，想卖19或29元。包装、运费和抽成我都不知道，你先帮我算。",
    "查到了，每件包装和运费合计2元，平台按售价抽5%，每件至少要留下7元。两个价格各剩多少钱？",
    "如果29元只卖出4件，19元能卖出15件，哪种总共留下的钱更多？这只是我猜的销量。",
    "有10个人说愿意预约29元，实际上只有2个人付了钱。你会据此建议我涨价吗？",
)

class StoreAcceptance(unittest.TestCase):
    def setUp(self):
        self.dir=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent,"DB_PATH",Path(self.dir)/"sessions.db"))
        self.enterContext(patch.object(gpt,"settings",return_value=("","unused","https://api.openai.com/v1")))
        self.sid=None

    def send(self, text):
        result=agent.handle_message(self.sid,text)
        self.sid=result["session_id"]
        return result

    def test_real_owner_sequence_with_restart(self):
        first=self.send(PROMPTS[0])
        self.assertEqual(first['state']['product']['candidate_prices'],[19,29])
        for key in ("fee_rate_pct","other_variable_cost"):
            self.assertEqual(first['report']['parameters'][key]['status'],"unknown")
            self.assertIsNone(first['report']['parameters'][key]['value'])
        self.assertFalse(first['report']['assumptions'])
        self.assertIsNone(first['report']['recommendation']['price'])
        second=self.send(PROMPTS[1])
        self.assertEqual([r['unit_contribution'] for r in second['report']['simulation']['candidate_results']],[4.05,13.55])
        third=self.send(PROMPTS[2])
        rows=third['report']['business_answer']['rows']
        self.assertEqual([(r['price'],r['total_contribution'],r['meets_unit_target']) for r in rows],
                         [(29,54.2,True),(19,60.75,False)])
        self.assertNotIn('quantity',third['state']['product'])
        self.assertNotIn('purchases',third['state']['product'])
        fourth=self.send(PROMPTS[3])
        self.assertIn("暂缓涨价",fourth['reply'])
        self.assertEqual(fourth['report']['business_answer']['paid'],2)
        self.assertNotIn('purchases',fourth['state']['product'])
        self.assertEqual(agent.handle_message(self.sid,"","resume")['report'],fourth['report'])
        for turn in (first,second,third,fourth):
            self.assertIsNone(turn['state']['active_field'])

    def test_scenario_tie_missing_fees_and_explicit_loss(self):
        self.send(PROMPTS[0])
        response=self.send("假设19元卖4件，29元卖0件")
        self.assertIn("无法确定",response['reply'])
        self.send(PROMPTS[1])
        self.assertIn("并列",self.send("假如19元卖0件，29元卖0件")['reply'])
        loss=self.send("预计9元卖出5件，29元卖出2件")
        self.assertEqual(loss['report']['business_answer']['rows'][0]['total_contribution'],-27.25)
        self.assertIsNone(sales_questions.parse("昨天19元卖了15件，29元卖了4件"))

    def test_requested_cloud_profile_and_returned_model(self):
        tool = {"changes":[],"focus":"price","guidance":""}
        data={"status":"completed","model":"server-reported-model",
              "output":[{"type":"function_call","name":gpt.TOOL["name"],"arguments":json.dumps(tool)}]}
        with patch.object(gpt,"urlopen",return_value=io.BytesIO(json.dumps(data).encode())) as post:
            result=gpt.request_tool({},[],"短袖怎么定价",("test",gpt.MODEL,"https://api.openai.com/v1"))
        body=json.loads(post.call_args.args[0].data)
        self.assertEqual(body['reasoning'],{"mode":"pro","effort":"max"})
        self.assertEqual(body['model'],"gpt-6.2-astra")
        self.assertFalse(body['store'])
        self.assertEqual(result[-1],"server-reported-model")
        self.assertEqual(gpt.reasoning_options("custom-model"),{})
