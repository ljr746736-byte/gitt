"""Windows-only, per-user updates from the PricePilot team's fixed HTTPS channel."""
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

CHANNEL = "https://raw.githubusercontent.com/ljr746736-byte/gitt/windows-updates/updates/"
MAX_PACKAGE = 4 * 1024 * 1024
VERSION_RE = re.compile(r"(?:0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3})){2}")
REQUIRED = {"VERSION", "desktop_window.py", "native_host.py", "windows_update.py", "backend/__init__.py", "frontend/ui-v1.html"}

def number(version):
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise ValueError("更新版本号无效")
    return tuple(map(int, version.split(".")))

class FixedOrigin(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("更新来源发生跳转，请稍后重试")

def read_channel(filename, limit):
    request = urllib.request.Request(CHANNEL + filename, headers={"User-Agent":"PricePilot-Update/1", "Cache-Control":"no-cache"})
    try:
        with urllib.request.build_opener(FixedOrigin()).open(request, timeout=12) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ValueError("更新频道还没有发布此文件。") from exc
        raise ValueError("更新服务暂时不可用，请稍后重试。") from exc
    except OSError as exc:
        raise ValueError("未能连接更新服务，可继续使用当前版本。") from exc
    if len(data) > limit:
        raise ValueError("更新文件超出大小限制")
    return data

def validate(manifest):
    if not isinstance(manifest, dict) or manifest.get("format") != 1:
        raise ValueError("更新清单格式不兼容")
    number(manifest.get("version"))
    if not re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("sha256", ""))):
        raise ValueError("更新文件缺少校验值")
    if type(manifest.get("bytes")) is not int or not 0 < manifest["bytes"] <= MAX_PACKAGE:
        raise ValueError("更新文件大小无效")
    if not isinstance(manifest.get("notes"), str) or len(manifest["notes"]) > 1500:
        raise ValueError("更新说明无效")
    return manifest

def install(versions, manifest, payload):
    validate(manifest)
    if len(payload) != manifest["bytes"] or hashlib.sha256(payload).hexdigest() != manifest["sha256"]:
        raise ValueError("更新校验失败，请重新检查更新")
    versions.mkdir(parents=True, exist_ok=True)
    destination = versions / manifest["version"]
    with tempfile.TemporaryDirectory(dir=versions, prefix=".staging-") as temporary:
        stage = Path(temporary) / "app"
        stage.mkdir()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            files = archive.infolist()
            if len(files) > 256 or sum(item.file_size for item in files) > 12 * 1024 * 1024:
                raise ValueError("更新包超出解压限制")
            seen = set()
            for item in files:
                name = item.filename
                if name not in REQUIRED and not re.fullmatch(r"backend/(?:[a-z_][a-z_0-9]*/)*[a-z_][a-z_0-9]*\.py", name):
                    raise ValueError("更新包文件路径无效")
                if name in seen or any(part.split('.')[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))} for part in name.split('/')):
                    raise ValueError("更新包含无效或重复的文件")
                seen.add(name)
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            if not REQUIRED <= seen or (stage / "VERSION").read_text("ascii").strip() != manifest["version"]:
                raise ValueError("更新包版本或文件不完整")
        (stage / ".digest").write_text(manifest["sha256"], encoding="ascii")
        if (destination / ".failed").exists():
            raise ValueError("此版本曾启动失败，已保留可用版本，请等待后续更新")
        try:
            stage.rename(destination)
        except OSError:
            if not (destination / ".digest").is_file() or (destination / ".digest").read_text("ascii") != manifest["sha256"]:
                raise

class WindowsUpdates:
    def __init__(self, data, current, restart, fetch=read_channel):
        number(current)
        self.current = current
        self.root = Path(data) / "updates"
        self.versions = self.root / "versions"
        self.preferences = self.root / "preferences.json"
        self.restart = restart
        self.fetch = fetch
        self.latest = None
        self.lock = threading.Lock()
        self.checked = False

    def automatic(self):
        try:
            return json.loads(self.preferences.read_text("utf-8")).get("automatic") is not False
        except (OSError, ValueError, AttributeError):
            return True

    def snapshot(self):
        pending = []
        if self.versions.is_dir():
            pending = [p.name for p in self.versions.iterdir() if VERSION_RE.fullmatch(p.name) and
                       (p / ".digest").is_file() and not (p / ".failed").exists() and number(p.name) > number(self.current)]
        staged = max(pending, key=number, default=None)
        available = self.latest and number(self.latest["version"]) > number(self.current)
        return {"current":self.current, "automatic":self.automatic(), "checked":self.checked, "staged":staged,
                "channel_version":self.latest["version"] if self.checked and self.latest else None,
                "available":self.latest["version"] if available else None, "notes":self.latest["notes"] if available else ""}

    def handle(self, action, body):
        with self.lock:
            if action == "status":
                return self.snapshot()
            if action == "preferences":
                if type(body.get("automatic")) is not bool:
                    raise ValueError("自动检查设置无效")
                self.root.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as out:
                    json.dump({"automatic":body["automatic"]}, out)
                os.replace(out.name, self.preferences)
            elif action == "check":
                self.checked = False
                self.latest = None
                self.latest = validate(json.loads(self.fetch("windows.json", 8192)))
                self.checked = True
            elif action == "apply":
                if not self.latest or number(self.latest["version"]) <= number(self.current):
                    raise ValueError("请先检查可用更新")
                v = self.latest["version"]
                try:
                    install(self.versions, self.latest, self.fetch(f"pricepilot-{v}.zip", self.latest["bytes"]))
                except (zipfile.BadZipFile, OSError) as exc:
                    raise ValueError("无法保存更新，当前版本仍可使用") from exc
            elif action == "restart":
                if not self.snapshot()["staged"]:
                    raise ValueError("尚无已准备好的更新")
                self.restart()
            else:
                raise KeyError(action)
            return self.snapshot()
