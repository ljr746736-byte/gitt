import io
import json
import os
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from backend import agent_orchestrator as agent, gpt_dialogue, haina, market_chat
from native_host import Device

PRICE_ROW = {"title":"测试款纯棉短袖", "page_price":"24.90", "mall_name":"测试店", "url":"https://example.com/shirt"}
REVIEW_ROW = {"entity_name":"测试款纯棉短袖","entity_comments":[
    {"attribute_name":"优点","attribute_value":"面料柔软","dimension":"面料","list_link":[{"link":"https://example.com/a","title":"测试来源 A"}]},
    {"attribute_name":"缺点","attribute_value":"尺码偏小","dimension":"尺码","list_link":[{"link":"https://example.com/b","title":"测试来源 B"}]},
    {"attribute_value":"不可证实","list_link":[{"link":"javascript:bad"}]}]}
PROMPT = "我开服装店，纯棉短袖进价12元，卖19还是29元？包装和抽成我不知道，先帮我算。"

def sample(key,query,kind,**kwargs):
    if kind=="review":
        return haina.parse({"success":True,"search_result":[REVIEW_ROW]},"review")
    return haina.parse({"error_code":0,"data":{"rows":[PRICE_ROW,{**PRICE_ROW,"title":"衣架收纳袋","page_price":"1","url":"https://example.com/other"}]}},"product")

class ChatMarket(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"PRICEPILOT_SERVICE_URL": ""}))
        temp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent,"DB_PATH",Path(temp)/"initial"))
        self.enterContext(patch.object(gpt_dialogue,"settings",gpt_dialogue.settings))
        self.device=Device(temp,"")
        self.device.market_key="test-only"
        self.sid=None
        self.lookup=self.enterContext(patch.object(haina,"lookup",side_effect=sample))

    def say(self, text):
        res=self.device.handle("/api/agent/message",{"session_id":self.sid,"message":text})
        self.sid=res["session_id"]
        return res

    def test_decision_without_market_keyword_runs_both_and_keeps_sources_on_reopen(self):
        r=self.say(PROMPT)
        self.assertEqual(sorted(call.args[2] for call in self.lookup.call_args_list),["product","review"])
        self.assertTrue(all(call.args[1]=="纯棉 短袖" for call in self.lookup.call_args_list))
        self.assertIn("先报 29 元",r["reply"])
        self.assertIn("24.9 元",r["reply"])
        self.assertIn("尺码偏小",r["reply"])
        self.assertIn("高于这批报价",r["reply"])
        self.assertNotIn("打开「商品比价」",r["reply"])
        self.assertNotIn("不可证实",r["reply"])
        self.assertEqual(len(r["report"]["market_lookup"]["items"]),3)
        self.assertIsNone(r["report"]["recommendation"]["price"])
        self.assertFalse(r["report"]["auto_execute"])
        res=self.device.handle("/api/agent/message",{"action":"resume","session_id":self.sid})
        self.assertEqual(res["state"]["history"][-1]["market"]["items"],r["report"]["market_lookup"]["items"])
        self.assertEqual(self.lookup.call_count,2)
        r=self.say("顾客都怎么说？")
        self.assertEqual(self.lookup.call_count,2)
        self.assertTrue(all(row["cached"] for row in r["state"]["history"][-1]["market"]["items"]))

    def test_single_price_in_an_ordinary_shop_question(self):
        r=self.say("短袖进价12元，29元会不会太贵？")
        self.assertEqual(r["state"]["product"]["candidate_prices"],[29])
        self.assertIn("29 元高于这批报价",r["reply"])
        self.assertIn("24.9 元",r["reply"])

    def test_market_lookup_in_same_turn_as_daily_markdown_decision(self):
        self.lookup.side_effect = None
        self.lookup.return_value = [{"title":f"保温杯 {i} 号","price":10+i,"price_type":"标价",
                                    "source":"测试店","url":f"https://example.com/cup/{i}"} for i in range(20)]
        question = ("我开了一家小店，准备卖保温杯。请用海纳查「保温杯」的商品报价，列出商品名称、价格和来源链接。"
                    "我这款保温杯每个进价22元，包装2元，运费0元，平台抽成5%。现在卖49元，一天能卖10个。"
                    "我想降到39元。按这两档售价，每卖一个各能剩多少钱？降价后一天至少要卖几个，才能跟现在一天赚得一样多？")
        reply = self.say(question)
        product = reply["state"]["product"]
        self.assertEqual(product["name"], "保温杯")
        self.assertNotIn("quantity", product)
        turn = reply["state"]["history"][-1]
        self.assertTrue(turn["summary"].startswith("建议先维持 49 元"))
        for expected in ("22.55", "13.05", "225.50", "至少卖 18 件"):
            self.assertIn(expected,turn["summary"])
        self.assertNotIn("商品报价",turn["summary"])
        self.assertIn("20条商品报价",turn["market"]["text"])
        self.assertIn("向上取整",turn["calculation"])
        again = self.say("为什么要这样定价？")
        self.assertEqual(again["report"]["business_answer"]["required_units"],18)
        self.assertEqual(self.lookup.call_count,1)

    def test_unit_math_and_rate_correction_return_without_waiting_for_either_provider(self):
        self.device.key="test-only"
        with patch.object(gpt_dialogue, "request_tool") as model:
            first=self.say("短袖进价12元，包装1元，抽成5%，卖19元或29元，每件各剩多少钱？")
            self.assertIn("5.05",first["reply"])
            self.assertIn("14.55",first["reply"])
            revised=self.say("抽成从5%改成8%，其他不变，再算一次。")
            self.assertIn("4.48",revised["reply"])
            self.assertIn("13.68",revised["reply"])
            self.assertNotIn("？",revised["reply"])
            model.assert_not_called()
            self.lookup.assert_not_called()
            model.return_value=[],None,"","test-model"
            mixed=self.say("每件剩多少钱？也帮我查这款的网上价格和评价。")
            model.assert_called_once()
            self.assertIn("24.9 元",mixed["reply"])
            self.assertIn("尺码偏小",mixed["reply"])

    def test_no_key_ask_once_then_search_in_place_and_respect_opt_out(self):
        self.device.market_key=""
        r=self.say("帮我查一下商品评价")
        self.assertIn("发品名或款号",r["reply"])
        r=self.say("纯棉短袖")
        self.assertTrue(r["state"]["history"][-1]["market"]["needs_key"])
        self.assertEqual(self.lookup.call_count,0)
        self.device.market_key="test-only"
        r=self.say("帮我查「纯棉短袖」的评价")
        self.assertIn("尺码偏小",r["reply"])
        self.assertEqual(self.lookup.call_count,1)
        r=self.say("不要联网，短袖进价12元，卖19还是29元？先算")
        self.assertEqual(self.lookup.call_count,1)

    def test_prices_survive_review_denial_empty_irrelevant_results_not_invented(self):
        def limited(key,query,kind,**kw):
            if kind=="review": raise haina.HainaError("商品评论未授权")
            return sample(key,query,kind)
        self.lookup.side_effect=limited
        r=self.say(PROMPT)
        self.assertIn("24.9 元",r["reply"])
        self.assertIn("商品评论未授权",r["reply"])
        self.assertNotIn("尺码偏小",r["reply"])
        self.lookup.side_effect=lambda *a,**kw:[]
        self.device.last_lookup.clear()
        r=self.say("重新查「不同款衬衫」的评价")
        self.assertIn("没有能核对来源",r["reply"])

    def test_explicit_named_product_and_stale_price_on_outage(self):
        p=market_chat.request("帮我查一下索尼 WH1000XM6 的商品评价",None,{}, {},True)
        self.assertEqual(p["query"],"索尼 WH1000XM6")
        self.say(PROMPT)
        self.lookup.side_effect=haina.HainaError("网络超时")
        self.device.last_lookup.clear()
        r=self.say("重新查这款的网上价格")
        self.assertIn("历史记录",r["reply"])
        self.assertTrue(r["state"]["history"][-1]["market"]["items"][0]["cached"])

class MCPContract(unittest.TestCase):
    def test_api_denied_mcp_negotiates_advertised_tool_and_parses_sse(self):
        def wire(req,timeout):
            if req.full_url.endswith("/kg_comment/api/v1/search"):
                raise HTTPError(req.full_url,403,"forbidden",{},None)
            self.assertEqual(req.full_url,haina.GATEWAY+"/ai-mcp/streamable/mcp")
            self.assertEqual(req.get_header("X-api-key"),"test-only")
            data=json.loads(req.data)
            method=data["method"]
            if method=="initialize": result={"protocolVersion":"2025-06-18"}
            else:
                self.assertEqual(req.get_header("Mcp-session-id"),"test-session")
                result={"tools":[{"name":"product_comment_search","inputSchema":{"properties":{"query":{"type":"string"}}}}]}
            if method=="tools/call":
                self.assertEqual(data["params"],{"name":"product_comment_search","arguments":{"query":"短袖"}})
                result={"content":[{"type":"text","text":json.dumps({"success":True,"search_result":[REVIEW_ROW]})}]}
            body=json.dumps({"jsonrpc":"2.0","id":data.get("id"),"result":result}).encode()
            response=io.BytesIO(b"event: message\ndata: "+body+b"\n\n" if method=="tools/call" else body)
            response.headers=Message()
            response.headers["Content-Type"]="text/event-stream" if method=="tools/call" else "application/json"
            response.headers["Mcp-Session-Id"]="test-session"
            return response
        with patch.object(haina,"_open",side_effect=wire) as client:
            self.assertEqual([r["point"] for r in haina.lookup("test-only","短袖","review")],["面料柔软","尺码偏小"])
        self.assertEqual(client.call_count,5)
