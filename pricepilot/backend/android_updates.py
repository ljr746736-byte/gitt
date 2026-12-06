"""Check signed Android releases and hand verified downloads to the system installer."""
import hashlib
import json
import os
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

REPO = "ljr746736-byte/gitt"
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=100"
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3})){2}")
MAX_APK = 200 * 1024 * 1024


def version_key(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise ValueError("安卓版本号无效")
    return tuple(map(int, value.split(".")))


class GithubRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.hostname not in {
            "api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"
        } or url.username or url.password:
            raise ValueError("安卓更新地址无效")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_release(url):
    req = Request(url, headers={"User-Agent": "PricePilot-Android-Updater", "Cache-Control": "no-cache"})
    return build_opener(GithubRedirects()).open(req, timeout=20)


def select_release(items):
    if not isinstance(items, list):
        raise ValueError("安卓更新频道返回了无效数据")
    releases = []
    for item in items:
        tag = item.get("tag_name", "")
        version = tag.removeprefix("android-v")
        if item.get("draft") or item.get("prerelease") or tag == version or not VERSION.fullmatch(version):
            continue
        filename = f"PricePilot-{version}-Android-Release.apk"
        url = f"https://github.com/{REPO}/releases/download/{tag}/{filename}"
        for asset in item.get("assets", []):
            digest = asset.get("digest") or ""
            size = asset.get("size")
            if (asset.get("name") == filename and asset.get("browser_download_url") == url
                    and asset.get("state") == "uploaded" and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                    and type(size) is int and 0 < size <= MAX_APK):
                releases.append({"version": version, "url": url, "sha256": digest[7:], "bytes": size})
    if not releases:
        raise ValueError("安卓频道暂未提供可验证的正式版")
    return max(releases, key=lambda row: version_key(row["version"]))


class AndroidUpdates:
    def __init__(self, data, cache, current, installer, fetch=open_release):
        version_key(current)
        self.current = current
        self.preferences = Path(data) / "android-auto-update-off"
        self.directory = Path(cache) / "pricepilot-apks"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.apk = self.directory / "PricePilot.apk"
        self.record = self.directory / "release.json"
        self.installer = installer
        self.fetch = fetch
        self.latest = None
        self.lock = threading.Lock()

    def pending(self):
        try:
            entry = json.loads(self.record.read_text("utf-8"))
            if (version_key(entry["version"]) > version_key(self.current)
                    and self.apk.stat().st_size == entry["bytes"]
                    and (not self.latest or self.latest == entry)):
                return entry
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return None

    def snapshot(self):
        latest = self.latest and self.latest["version"]
        pending = self.pending()
        return {"current": self.current, "automatic": not self.preferences.exists(), "platform": "android",
                "checked": bool(latest), "channel_version": latest, "notes": "",
                "available": latest if latest and version_key(latest) > version_key(self.current) else None,
                "staged": pending["version"] if pending else None}

    def download(self, entry):
        temp = self.apk.with_suffix(".part")
        digest = hashlib.sha256()
        size = 0
        try:
            with self.fetch(entry["url"]) as resp, temp.open("wb") as out:
                while block := resp.read(256 * 1024):
                    size += len(block)
                    if size > entry["bytes"]:
                        raise ValueError("安卓更新大小不符，请重新检查")
                    out.write(block)
                    digest.update(block)
            if size != entry["bytes"] or digest.hexdigest() != entry["sha256"]:
                raise ValueError("安卓更新校验失败，请重试")
            os.replace(temp, self.apk)
            temp.write_text(json.dumps(entry), "utf-8")
            os.replace(temp, self.record)
        finally:
            temp.unlink(missing_ok=True)

    def handle(self, action, body):
        with self.lock:
            message = ""
            try:
                if action == "check":
                    self.latest = None
                    with self.fetch(RELEASES) as resp:
                        raw = resp.read(4 * 1024 * 1024 + 1)
                    if len(raw) > 4 * 1024 * 1024:
                        raise ValueError("安卓更新清单过大")
                    self.latest = select_release(json.loads(raw))
                elif action == "preferences":
                    if type(body.get("automatic")) is not bool:
                        raise ValueError("自动检查设置无效")
                    if body["automatic"]:
                        self.preferences.unlink(missing_ok=True)
                    else:
                        self.preferences.touch()
                elif action in ("apply", "restart"):
                    if action == "apply" and not self.pending():
                        if not self.snapshot()["available"]:
                            raise ValueError("请先检查可用更新")
                        self.download(self.latest)
                    entry = self.pending()
                    if not entry:
                        raise ValueError("请先检查并下载安卓更新")
                    with self.apk.open("rb") as saved:
                        if hashlib.file_digest(saved, "sha256").hexdigest() != entry["sha256"]:
                            self.record.unlink(missing_ok=True)
                            raise ValueError("下载的更新已损坏，请重试")
                    message = str(self.installer.openInstaller(entry["version"]))
                elif action != "status":
                    raise KeyError(action)
            except OSError as exc:
                raise ValueError("无法读取安卓正式版更新，请检查网络或可用空间后重试") from exc
            return {**self.snapshot(), "message": message}
