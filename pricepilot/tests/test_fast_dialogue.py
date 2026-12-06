import json
import os
import unittest
from unittest.mock import patch
from backend import gpt_dialogue as gpt


class FastDialogueTests(unittest.TestCase):
    def setUp(self):
        self.credentials = ("test-gpt", gpt.MODEL, "https://api.openai.com/v1")
        self.enterContext(patch.dict(os.environ, {"PRICEPILOT_MANAGED_PROVIDER":"1", "DEEPSEEK_API_KEY":"test-ds", "CREDENTIALS_DIRECTORY":""}))
        self.posts = []
        self.fail_flash = False

    def provider(self, body, credentials, timeout):
        self.posts.append((body, credentials, timeout))
        if credentials[2] == gpt.DEEPSEEK_ORIGIN and self.fail_flash:
            raise gpt.ProviderError("测试超时")
        args = {"changes":[], "focus":"method", "guidance":"记下实际付款人数。",
                "research":{"kinds":[],"subject":"","topics":[],"pricing_decision":False}}
        return {"status":"completed","model":credentials[1],"output":[{"type":"function_call",
                "name":gpt.TOOL["name"], "arguments":json.dumps(args)}]}

    def ask(self, question):
        with patch.object(gpt, "_post", side_effect=self.provider):
            return gpt.request_tool({},[],question,self.credentials)

    def test_flash_uses_separate_secret_and_returns_actual_model(self):
        self.assertEqual(self.ask("应该怎样试卖水杯？")[-1], gpt.DEEPSEEK_MODEL)
        body, credentials, timeout = self.posts[0]
        self.assertEqual((credentials[0], credentials[2]), ("test-ds", "https://api.deepseek.com"))
        self.assertEqual(body["reasoning"], {"effort":"none"})
        self.assertNotIn("store", body)
        self.assertEqual(len(self.posts), 1)

    def test_flash_failure_and_explicit_gpt(self):
        self.fail_flash = True
        self.assertEqual(self.ask("怎样试卖水杯？")[-1], gpt.MODEL)
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(self.posts[1][1], self.credentials)
        self.assertEqual(self.posts[1][0]["reasoning"], {"effort":"low"})
        self.posts.clear()
        self.ask("请用GPT帮我决定怎么记录")
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0][1], self.credentials)

    def test_no_flash_key_keeps_gpt_and_deep_mode(self):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY":""}):
            self.ask("卖杯子要记录什么？")
            self.assertEqual(self.posts[-1][0]["reasoning"], {"effort":"low"})
        self.ask("请用GPT深度分析不同情景")
        self.assertEqual(self.posts[-1][0]["reasoning"], {"mode":"pro","effort":"max"})
