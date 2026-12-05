import hashlib
import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock
from windows import activate_updates
from windows_update import WindowsUpdates, install

SOURCE = Path(__file__).resolve().parents[1]
FEED = SOURCE.parent / "updates"

class DesktopUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.manifest = json.loads((FEED / "windows.json").read_text("utf-8"))
        self.payload = (FEED / ("pricepilot-"+self.manifest["version"]+".zip")).read_bytes()
        self.restart = Mock()
        self.app = WindowsUpdates(self.data, "1.3.0", self.restart, self.fetch)

    def fetch(self, name, limit):
        return json.dumps(self.manifest).encode() if name == "windows.json" else self.payload

    def test_check_stage_restart_and_current(self):
        self.assertTrue(self.app.handle("status", {})["automatic"])
        self.assertEqual(self.app.handle("check", {})["available"], self.manifest["version"])
        self.assertFalse(self.app.versions.exists())
        self.assertEqual(self.app.handle("apply", {})["staged"], self.manifest["version"])
        self.app.handle("apply", {})
        self.app.handle("restart", {})
        self.restart.assert_called_once()
        new = WindowsUpdates(self.data, self.manifest["version"], self.restart, self.fetch)
        self.assertIsNone(new.handle("check", {})["available"])

    def test_preferences_survive_restart(self):
        self.app.handle("preferences", {"automatic":False})
        new = WindowsUpdates(self.data, "1.3.0", self.restart, self.fetch)
        self.assertFalse(new.handle("status", {})["automatic"])

    def test_bad_digest_never_activates(self):
        self.app.handle("check", {})
        self.payload = self.payload[:-1]+b"!"
        with self.assertRaises(ValueError):
            self.app.handle("apply", {})
        self.assertIsNone(self.app.handle("status", {})["staged"])

    def test_broken_release_cannot_be_reapplied(self):
        self.app.handle("check", {})
        self.app.handle("apply", {})
        (self.app.versions / self.manifest["version"] / ".failed").touch()
        with self.assertRaises(ValueError): self.app.handle("apply", {})
        self.assertIsNone(self.app.handle("status", {})["staged"])

    def test_archive_rejects_unexpected_path(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../outside","unexpected")
        payload = buf.getvalue()
        manifest = {**self.manifest,"bytes":len(payload),"sha256":hashlib.sha256(payload).hexdigest()}
        with self.assertRaises(ValueError): install(self.app.versions,manifest,payload)
        self.assertFalse((self.data / "outside").exists())

    def test_no_downgrade_or_unchecked_apply(self):
        with self.assertRaises(ValueError): self.app.handle("apply", {})
        newer = WindowsUpdates(self.data, "9.0.0", self.restart, self.fetch)
        self.assertIsNone(newer.handle("check", {})["available"])
        with self.assertRaises(ValueError): newer.handle("apply", {})

    def test_activation_preserves_shortcut_target_and_user_database(self):
        instance = self.data / "program"
        for rel in ("PricePilot.exe","runtime/python.exe","app/native_host.py","app/main.pyw","app/backend/agent_orchestrator.py"):
            path = instance / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"old")
        db = self.data / "private" / "agent_sessions.sqlite3"
        db.parent.mkdir()
        db.write_bytes(b"existing user data")
        for _ in range(2):
            activate_updates.activate(instance, self.data)
        self.assertEqual(db.read_bytes(), b"existing user data")
        self.assertEqual((instance/"PricePilot.exe").read_bytes(), b"old")
        self.assertEqual((instance/"app/main-before-updates.pyw").read_bytes(), b"old")
        self.assertEqual((instance/"app/main.pyw").read_bytes(), (SOURCE/"windows/main.pyw").read_bytes())
