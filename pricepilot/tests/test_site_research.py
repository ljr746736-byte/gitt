import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_orchestrator as agent, gpt_dialogue as gpt, haina, site_research
from native_host import Device

CITED="买家在相似款的晒物中提到水洗后变形。"
URL="https://post.smzdm.com/p/example-test/"
TIP="先洗一件样衣，向顾客展示洗后版型，再决定首批标价。"

def web_output(url=URL):
    text="没有依据的说法。\n"+CITED+"[来源]"
    offset=text.index("[来源]")
    return {"status":"completed","output":[{"type":"web_search_call","status":"completed"},
        {"type":"message","content":[{"type":"output_text","text":text,
         "annotations":[{"type":"url_citation","start_index":offset,"end_index":len(text),
                         "url":url,"title":"参考商品实测（测试资料）"}]}]}]}

class Research(unittest.TestCase):
    def setUp(self):
        temp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent,"DB_PATH",Path(temp)/"db"))
        self.enterContext(patch.object(gpt,"settings",gpt.settings))
        self.device=Device(temp,"");self.device.market_key=""
        self.device.key="unused-test";self.kinds=["review"];self.topic=["变形"]
        self.hosted=web_output()
        self.advice=TIP
        self.calls=[]
        def provider(req,timeout):
            body=json.loads(req.data);self.calls.append(body)
            kind=body.get("tools",[{}])[0].get("type")
            if kind=="function":
                research={"subject":"纯棉短袖","kinds":self.kinds,"topics":self.topic,"pricing_decision":False}
                args=json.dumps({"changes":[],"focus":"market","guidance":"","research":research})
                result={"status":"completed","model":"mock-model","output":[{"type":"function_call",
                        "name":gpt.TOOL["name"],"arguments":args}]}
            elif kind=="web_search":
                if isinstance(self.hosted, Exception): raise self.hosted
                result=self.hosted
            else:
                result={"status":"completed","output":[{"type":"message","content":[{"type":"output_text",
                        "text":json.dumps({"advice":self.advice,"id":1},ensure_ascii=False)}]}]}
            return io.BytesIO(json.dumps(result).encode())
        self.enterContext(patch.object(gpt,"urlopen",side_effect=provider))

    def say(self,question):
        return self.device.handle("/api/agent/message",{"message":question})

    def test_implicit_question_searches_and_presents_only_cited_evidence(self):
        r=self.say("纯棉短袖进价12元，穿完下水变形吗？")
        self.assertIn(CITED,r["reply"]);self.assertIn(TIP,r["reply"])
        self.assertNotIn("没有依据",r["reply"]);self.assertNotIn("密钥",r["reply"])
        self.assertEqual(len(self.calls),3)
        web=self.calls[1]
        self.assertEqual(web["tools"][0]["filters"]["allowed_domains"],list(site_research.DOMAINS))
        query=json.loads(web["input"][-1]["content"])
        self.assertEqual(query["商品"],"纯棉短袖")
        self.assertEqual(query["关注点"],["变形"])
        self.assertNotIn("12",str(query))
        self.assertIn(CITED,self.calls[2]["input"][-1]["content"])
        resumed=self.device.handle("/api/agent/message",{"action":"resume","session_id":r["session_id"]})
        cites=resumed["state"]["history"][-1]["market"]["citations"]
        self.assertEqual(cites[0]["sources"][0]["url"],URL);self.assertEqual(len(self.calls),3)

    def test_open_web_question_avoids_unsupported_haina_endpoint(self):
        self.kinds=["web"];self.topic=["退换货"]
        self.device.market_key="unused-test"
        with patch.object(haina,"lookup") as provider:
            self.say("纯棉短袖的退换货条款有哪些？")
            provider.assert_not_called()
        self.assertIn("退换货",self.calls[1]["input"][-1]["content"])

    def test_deal_evidence_goes_back_to_model_without_public_search(self):
        self.kinds=["deal"];self.topic=[]
        self.device.market_key="unused-test"
        with patch.object(haina,"lookup",return_value=[{"title":"纯棉短袖","price":21,"price_type":"爆料优惠价",
                 "source":"样本店","conditions":"限会员","url":URL}]) as provider:
            r=self.say("纯棉短袖别人家券后卖多少？")
        self.assertEqual(provider.call_args.args[2],"deal")
        self.assertIn("21 元",r["reply"]);self.assertIn("限会员",r["reply"])
        self.assertEqual(len(self.calls),2)
        self.assertIn("限会员",self.calls[1]["input"][-1]["content"])

    def test_irrelevant_review_topics_fall_back_to_public_search(self):
        self.device.market_key="unused-test"
        with patch.object(haina,"lookup",return_value=[{"title":"纯棉短袖","point":"面料柔软",
                 "type":"优点","source":"样本","url":URL}]):
            r=self.say("纯棉短袖下水会变形吗？")
        self.assertIn("面料柔软",r["reply"]);self.assertIn(CITED,r["reply"])
        self.assertEqual(self.calls[1]["tools"][0]["type"],"web_search")

    def test_only_selected_site_counts_and_prices_are_not_invented(self):
        self.hosted=web_output("https://smzdm.com.example.net/item")
        r=self.say("纯棉短袖会变形吗？")
        self.assertNotIn(CITED,r["reply"]);self.assertIn("未查到",r["reply"])
        self.assertEqual(len(self.calls),2)
        self.hosted=web_output();self.advice="必卖88元"
        self.assertNotIn("88元",self.say("纯棉短袖会变形吗？")["reply"])

    def test_offline_and_search_failure(self):
        with patch.object(haina,"lookup") as provider:
            r=self.say("不要联网，短袖进价12元，卖19还是29？先帮我算。")
            self.assertEqual(self.calls,[]);provider.assert_not_called();self.assertIn("29",r["reply"])
        self.hosted=OSError()
        r=self.say("纯棉短袖下水会变形吗？")
        self.assertIn("公开网页检索未完成",r["reply"]);self.assertNotIn(CITED,r["reply"])
