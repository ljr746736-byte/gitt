import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import agent_orchestrator as agent, gpt_dialogue as gpt, haina, research_activity as activity
from backend.market_knowledge import Knowledge
from backend.price_history import PriceHistory
from native_host import Device

class LiveActivity(unittest.TestCase):
    def test_public_summary_only_and_incremental_events(self):
        frames=[{"type":"response.reasoning_summary_text.delta","item_id":"stage","summary_index":0,"delta":"核对"},
                {"type":"response.reasoning_text.delta","delta":"PRIVATE_RAW_TEST"},
                {"type":"response.reasoning_summary_text.delta","item_id":"stage","summary_index":0,"delta":"报价"},
                {"type":"response.web_search_call.searching"},
                {"type":"response.completed","response":{"status":"completed"}}]
        wire=io.BytesIO(b"".join(b"data: "+json.dumps(f).encode()+b"\n\n" for f in frames))
        sent=[]
        with activity.observe(sent.append) as trail:
            self.assertEqual(gpt.read_stream(wire)["status"],"completed")
            self.assertEqual(trail.events[0]["detail"],"核对报价")
            self.assertEqual([f["index"] for f in sent],[0,0,1])
            self.assertNotIn("PRIVATE_RAW_TEST",str(sent))

    def test_history_migration_dedup_and_chat_recall_offline(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(agent,"DB_PATH",Path(tmp)/"db"), patch.object(gpt,"settings",gpt.settings):
            history=PriceHistory(Path(tmp)/"agent_sessions.sqlite3")
            snap=history.save("海纳","纯棉 短袖",[{"title":"纯棉短袖样品","price":24.9,"url":"https://www.smzdm.com/p/test","source":"测试店","price_type":"页面标价"}])
            device=Device(tmp,"");device.key="unused-test"
            device.knowledge.remember_snapshot(snap)
            self.assertEqual(len(Knowledge(device.database).find("纯棉短袖")),1)
            self.assertEqual(device.handle("/api/knowledge/search",{"query":"短袖"})["entries"][0]["checked"],snap["checked_at"])
            with patch.object(gpt,"urlopen") as remote,patch.object(haina,"lookup") as market:
                r=device.handle("/api/agent/message",{"message":"上次查的「纯棉短袖」有什么资料？"})
                remote.assert_not_called();market.assert_not_called()
            self.assertIn("24.9",r["reply"]);self.assertNotIn("unit_cost",r["state"]["product"])

    def test_unfinished_stream_terminates_without_claim_of_success(self):
        with self.assertRaises(gpt.ProviderError):
            gpt.read_stream(io.BytesIO(b'data: {"type":"response.in_progress"}\n\n'))
