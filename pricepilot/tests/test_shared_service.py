import json
import os
import shutil
import ssl
import subprocess
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener

import native_host
from backend import gpt_dialogue as gpt, shared_service, research_activity
from service.gateway import server


class SharedServiceTests(unittest.TestCase):
    def setUp(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.data=Path(tmp)
        self.env=self.enterContext(patch.dict(os.environ,{"PRICEPILOT_SERVICE_URL":"https://unit.test","OPENAI_API_KEY":"operator-gpt-test","SMZDM_API_KEY":"operator-market-test"}))
        self.srv=server(0,self.data/"quota.sqlite3",8)
        self.origin="http://127.0.0.1:"+str(self.srv.server_port)
        threading.Thread(target=self.srv.serve_forever,daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.addCleanup(native_host.stop)
        self.http=build_opener(ProxyHandler({}))
        self.client=self.device()

    def device(self):
        native_host.start(self.data/"shop","<head></head>")
        client=native_host._active.device.key
        def send(req,timeout):
            local=Request(req.full_url.replace("https://unit.test",self.origin),data=req.data,headers=dict(req.header_items()))
            assert "operator-" not in str(local.header_items())
            return self.http.open(local,timeout=timeout)
        client.open=send
        return client

    def test_shared_chat_restart_and_market(self):
        def fake(body,credentials,timeout):
            self.assertEqual(credentials[0],"operator-gpt-test")
            args={"changes":[],"focus":"price","guidance":""}
            return {"status":"completed","model":"observed-model","output":[{"type":"function_call","name":gpt.TOOL["name"],"arguments":json.dumps(args)}]}
        with patch.object(gpt,"_post",side_effect=fake):
            with research_activity.observe(lambda event: None):
                answer=gpt.request_tool({},[],"短袖卖多少？",native_host._active.device.settings())
            self.assertEqual(answer[3],"observed-model")
        original=self.client.install_id
        native_host.stop()
        self.client=self.device()
        self.assertEqual(self.client.install_id,original)
        from backend import haina
        with patch.object(haina,"lookup",return_value=[]) as lookup:
            self.assertEqual(self.client.call("market",{"query":"短袖","kind":"product"}),[])
            self.assertEqual(lookup.call_args.args,("operator-market-test","短袖","product"))
        self.assertNotIn(b"operator-", (self.data/"shop"/"agent_sessions.sqlite3").read_bytes())

    def test_operator_check_requires_a_real_answer_and_priced_result(self):
        device = native_host._active.device
        answer = dict(changes=[], focus="method", guidance="按同款记录试用后的退货原因。", model="fixture", research={})
        with patch.object(self.srv.ops, "run", return_value=answer):
            self.assertTrue(device.handle("/api/model/check", {})["ok"])
            r = device.handle("/api/agent/message", {"message":"我想给试用装做调研，怎么避免只统计喜欢的人？"})
            self.assertIn(answer["guidance"], r["reply"])
        with patch.object(self.srv.ops, "run", return_value=[]):
            self.assertFalse(device.handle("/api/market/check", {})["ok"])
        with patch.object(self.srv.ops, "run", return_value=[dict(title="保温杯",price=29,url="https://example.org/cup")]):
            self.assertTrue(device.handle("/api/market/check", {})["ok"])

    def test_global_limit_survives_restart_and_new_install_ids(self):
        from service.gateway import Limits
        for i in range(8):
            self.assertTrue(self.srv.limits.reserve("ip"+str(i),"device"+str(i)))
        self.assertFalse(Limits(self.data/"quota.sqlite3",8).reserve("another-address","another-install"))

    def test_upstream_failure_is_sanitized_and_offline_calculation_survives(self):
        with patch.object(self.srv.ops,"run",side_effect=RuntimeError("operator-gpt-test")):
            with self.assertRaises(shared_service.Unavailable) as err:
                self.client.call("market",{"query":"短袖","kind":"product"})
            self.assertNotIn("operator-",str(err.exception))
            result=native_host._active.device.handle("/api/agent/message",{"message":"不要联网，短袖进价12元，包装1元，抽成5%，卖19或29元先算"})
            self.assertIn("14.55",result["reply"])

    @unittest.skipUnless(shutil.which("openssl"), "temporary test certificate requires openssl")
    def test_new_store_uses_verified_tls_without_a_provider_key(self):
        cert, key = self.data / "test.crt", self.data / "test.key"
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes",
                        "-keyout",str(key),"-out",str(cert),"-days","1","-subj","/CN=127.0.0.1",
                        "-addext","subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
        tls_server = server(0, self.data / "tls-quota.db", 10)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        tls_server.socket = ctx.wrap_socket(tls_server.socket, server_side=True)
        threading.Thread(target=tls_server.serve_forever, daemon=True).start()
        self.addCleanup(tls_server.server_close)
        self.addCleanup(tls_server.shutdown)
        tls_origin = "https://127.0.0.1:" + str(tls_server.server_port)
        # Only the separately hosted gateway retains the simulated operator credentials.
        with patch.dict(os.environ, {"PRICEPILOT_SERVICE_URL": tls_origin, "SSL_CERT_FILE": str(cert),
                                     "NO_PROXY": "127.0.0.1", "OPENAI_API_KEY": "", "SMZDM_API_KEY": ""}):
            client = shared_service.Service.configured(self.data / "fresh-store.db")
            self.assertNotEqual(client.install_id, self.client.install_id)
            with patch.object(tls_server.ops, "run", return_value=[{"price":29}]) as run:
                offers = client.call("market", {"query":"短袖","kind":"product"})
                self.assertEqual(offers, [{"price":29}])
                run.assert_called_once_with("market", {"query":"短袖","kind":"product"})

    def test_health_is_nonsecret_and_arbitrary_proxy_not_supported(self):
        with self.http.open(self.origin+"/pricing/v1/health") as res:
            payload=json.load(res)
        self.assertEqual(payload,{"service":"PricePilot","protocol":1,"model_configured":True,"market_configured":True})
        with self.assertRaises(HTTPError) as err:
            self.http.open(Request(self.origin+"/v1/responses",data=b"{}"))
        self.assertEqual(err.exception.code,404)
        with self.assertRaises(ValueError):
            shared_service.https_origin("http://unit.test")
