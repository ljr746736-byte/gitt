import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import native_host
from backend import agent_orchestrator

CASE = "我卖短袖，进货价12元，包装和运费2元，平台抽成5%，每件至少留7元，卖19元还是29元？"
PAGE = (Path(__file__).resolve().parents[1]/"frontend/ui-v1.html").read_text("utf-8")


class NativeEntryTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(agent_orchestrator, "DB_PATH", agent_orchestrator.DB_PATH).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(native_host.stop)
        self.client = build_opener(ProxyHandler({}))
        self.open_app()

    def open_app(self):
        self.entry = native_host.start(self.tmp.name, PAGE)
        self.origin, self.token = self.entry.split("/open/")
        self.headers = {"Content-Type": "application/json", "Authorization":"Bearer "+self.token}

    def post(self, path, payload, headers=None):
        req = Request(self.origin+path,data=json.dumps(payload).encode(),headers=self.headers if headers is None else headers)
        return json.load(self.client.open(req, timeout=5))

    def test_window_page_and_protected_local_routes(self):
        with self.client.open(self.entry) as res:
            html = res.read().decode()
            self.assertIn("模型设置",html)
            self.assertIn("window.pricePilotSession=",html)
            self.assertIn("frame-ancestors 'none'",res.headers["Content-Security-Policy"])
        for headers in [{"Content-Type":"application/json"},dict(self.headers,Origin="https://elsewhere.invalid")]:
            with self.assertRaises(HTTPError) as err:
                self.post("/api/model",{"key":"dummy"},headers)
            self.assertEqual(err.exception.code,403)

    def test_price_progression_restores_after_process_restart(self):
        first = self.post("/api/agent/message",{"message":CASE})
        second = self.post("/api/agent/message",{"session_id":first["session_id"],"message":"每件只留4元，优先成交"})
        self.assertEqual((first["report"]["recommendation"]["price"],second["report"]["recommendation"]["price"]),(29,19))
        native_host.stop()
        self.open_app()
        resumed = self.post("/api/agent/message",{"action":"resume"})
        self.assertEqual(first["session_id"],resumed["session_id"])
        self.assertEqual(len(resumed["state"]["history"]),4)

    def test_credential_is_ephemeral_and_never_echoed(self):
        secret = "device-test-placeholder"
        configured = self.post("/api/model",{"key":secret,"model":"test-model"})
        self.assertTrue(configured["configured"])
        self.assertNotIn(secret,str(configured))
        self.assertEqual(native_host.gpt_dialogue.settings()[0],secret)
        native_host.stop()
        self.open_app()
        self.assertFalse(native_host.gpt_dialogue.settings()[0])
        with sqlite3.connect(Path(self.tmp.name)/"agent_sessions.sqlite3") as db:
            self.assertNotIn(secret,"\n".join(db.iterdump()))

    def test_verify_uses_requested_model_and_keeps_old_config_on_failure(self):
        model,n="gpt-6.2-astra","demo-credential"
        with patch.object(native_host.gpt_dialogue,"request_tool",return_value=([],"price","",model)) as verify:
            result=self.post("/api/model",{"key":n,"verify":True})
        self.assertEqual(result["verified_model"],model)
        self.assertEqual(verify.call_args.args[-1],(n,model,"https://api.openai.com/v1"))
        with patch.object(native_host.gpt_dialogue,"request_tool",side_effect=native_host.gpt_dialogue.ProviderError("401")):
            with self.assertRaises(HTTPError) as error:
                self.post("/api/model",{"key":"invalid","verify":True})
        self.assertEqual(error.exception.code,502)
        self.assertEqual(native_host.gpt_dialogue.settings()[0],n)

    def test_invalid_model_and_removal(self):
        with self.assertRaises(HTTPError) as err:
            self.post("/api/model",{"key":"sample","model":"bad\nmodel"})
        self.assertEqual(err.exception.code,400)
        self.post("/api/model",{"key":"sample"})
        self.assertFalse(self.post("/api/model",{"key":""})["configured"])
