import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_orchestrator as agent, gpt_dialogue, shared_service


class ChatSubmissionTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.sqlite3"
        self.enterContext(patch.object(agent, "DB_PATH", path))
        self.client = shared_service.Service("https://example.invalid", path)
        self.enterContext(patch.object(gpt_dialogue, "settings", return_value=(self.client, gpt_dialogue.MODEL, "")))

    def test_dictated_amounts_and_retry_after_lost_reply(self):
        text = "短袖进价十二块，包装一块，抽成百分之五，卖十九块还是二十九块，每件剩多少钱？"
        receipt = {"request_id": "a"*32}
        with patch.object(self.client, "open", side_effect=AssertionError("arithmetic used network")):
            first = agent.handle_message("shop", text, extra=receipt)
            self.assertIn("14.55", first["reply"])
            self.assertIn("5.05", first["reply"])
            replay = agent.handle_message("shop", text, extra=receipt)
            self.assertEqual(first["state"]["history"], replay["state"]["history"])
            with self.assertRaisesRegex(ValueError, "另一条"):
                agent.handle_message("shop", "包装改为2元", extra=receipt)
            new_turn = agent.handle_message("shop", text, extra={"request_id":"b"*32})
            self.assertEqual(len(new_turn["state"]["history"]), 4)

    def test_empty_model_payload_still_produces_an_answer(self):
        with patch.object(self.client, "call", return_value=None):
            result = agent.handle_message("shop", "我想了解怎么算房租")
        self.assertIn("本机回答", result["reply"])
        self.assertEqual(result["state"]["history"][-1]["text"], result["reply"])

    def test_stalled_provider_releases_turn_and_ignores_late_result(self):
        release = threading.Event()
        def stall(*args, **kwargs):
            release.wait(3)
            raise TimeoutError()
        try:
            with patch.object(shared_service, "CHAT_ONLINE_SECONDS", .12), patch.object(self.client, "open", side_effect=stall) as http:
                start = time.monotonic()
                result = agent.handle_message("shop", "这款短袖进价12元，想卖19或29元，应该怎么试卖？")
                self.assertLess(time.monotonic()-start, 1.5)
                self.assertIn("本机回答", result["reply"])
                with shared_service.chat_time_budget():
                    for i in range(2):
                        with self.assertRaises(shared_service.Unavailable):
                            self.client.call("market", {})
                self.assertEqual(http.call_count, 2)
        finally:
            release.set()
        self.assertEqual(len(agent.load_session("shop")["history"]),2)
