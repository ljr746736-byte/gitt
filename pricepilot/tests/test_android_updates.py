import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from backend.android_updates import AndroidUpdates, RELEASES, REPO, select_release


def release(version, payload):
    tag = f"android-v{version}"
    name = f"PricePilot-{version}-Android-Release.apk"
    asset = {"name": name, "browser_download_url": f"https://github.com/{REPO}/releases/download/{tag}/{name}",
             "size": len(payload), "digest": "sha256:" + hashlib.sha256(payload).hexdigest(), "state": "uploaded"}
    return {"tag_name": tag, "assets": [asset]}


class AndroidUpdateTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bytes = b"test APK payload"
        self.release = release("1.7.16", self.bytes)
        self.installer = Mock()
        self.installer.openInstaller.return_value = "请在安卓系统弹窗中确认更新。"
        self.app = AndroidUpdates(folder, folder, "1.7.15", self.installer, self.fetch)

    def fetch(self, url):
        if url == RELEASES:
            return io.BytesIO(json.dumps([self.release]).encode())
        self.assertEqual(url, self.release["assets"][0]["browser_download_url"])
        return io.BytesIO(self.bytes)

    def test_check_and_install_only_after_user_confirms(self):
        self.assertEqual(self.app.handle("check", {})["available"], "1.7.16")
        self.installer.openInstaller.assert_not_called()
        self.assertFalse(self.app.apk.exists())
        result = self.app.handle("apply", {})
        self.assertEqual(result["staged"], "1.7.16")
        self.installer.openInstaller.assert_called_once_with("1.7.16")
        self.assertEqual(self.app.apk.read_bytes(), self.bytes)
        self.app.handle("preferences", {"automatic": False})
        restarted = AndroidUpdates(self.app.preferences.parent, self.app.directory.parent,
                                   "1.7.15", self.installer, self.fetch)
        self.assertFalse(restarted.handle("status", {})["automatic"])
        self.assertEqual(restarted.handle("restart", {})["message"], self.installer.openInstaller.return_value)
        self.assertEqual(self.installer.openInstaller.call_count, 2)
        upgraded = AndroidUpdates(self.app.preferences.parent, self.app.directory.parent,
                                  "1.7.16", self.installer, self.fetch)
        self.assertIsNone(upgraded.handle("check", {})["available"])
        self.assertIsNone(upgraded.handle("status", {})["staged"])

    def test_bad_download_never_reaches_installer(self):
        self.app.handle("check", {})
        self.bytes = b"bad content"
        with self.assertRaises(ValueError):
            self.app.handle("apply", {})
        self.installer.openInstaller.assert_not_called()
        self.assertFalse(self.app.apk.exists())
        self.assertIsNone(self.app.pending())

    def test_unknown_older_preview_and_foreign_binaries_do_not_offer_an_update(self):
        self.release = release("1.7.11", self.bytes)
        self.assertIsNone(self.app.handle("check", {})["available"])
        with self.assertRaises(ValueError):
            self.app.handle("apply", {})
        for overrides in ({"prerelease": True}, {"draft": True}, {"tag_name": "windows-v2.0.0"}):
            with self.assertRaises(ValueError):
                select_release([{**self.release, **overrides}])
        self.release["assets"][0]["browser_download_url"] = "https://example.com/app.apk"
        with self.assertRaises(ValueError):
            select_release([self.release])
