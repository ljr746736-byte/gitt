"""Run on the PricePilot server. Accept a hidden key and test it before activating it."""
import fcntl
import getpass
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

UNIT = "pricepilot-managed.service"
ROOT = Path("/opt/pricepilot-managed")
CREDENTIAL = Path("/etc/pricepilot-managed/OPENAI_API_KEY")
PROMPT = "请用GPT回答：想试卖一款保温杯，第一天应记录哪两项数据？"


def atomic_write(target, value):
    fd, name = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


def model_name(default):
    pid = subprocess.check_output(["systemctl", "show", "--value", "-p", "MainPID", UNIT], text=True).strip()
    if pid.isdigit() and int(pid) > 0:
        for item in Path("/proc", pid, "environ").read_bytes().split(b"\0"):
            if item.startswith(b"OPENAI_MODEL="):
                return item.partition(b"=")[2].decode() or default
    return default


def test_gateway():
    local = build_opener(ProxyHandler({}))
    origin = "http://127.0.0.1:8879/pricing/v1/"
    for _ in range(24):
        try:
            with local.open(origin + "health", timeout=2) as resp:
                if json.load(resp).get("model_configured"):
                    break
        except (OSError, ValueError):
            pass
        time.sleep(.5)
    else:
        raise RuntimeError("东京定价服务未能启动。")
    request = Request(origin + "dialogue", data=json.dumps(
        {"product": {}, "history": [], "message": PROMPT}).encode(),
        headers={"Content-Type": "application/json", "X-PricePilot-Install": uuid.uuid4().hex})
    try:
        with local.open(request, timeout=250) as resp:
            answer = json.load(resp).get("value", {})
    except HTTPError as error:
        raise RuntimeError(f"东京定价服务返回 HTTP {error.code}。") from None
    if not isinstance(answer, dict) or not answer.get("model") or not isinstance(answer.get("changes"), list) or str(answer["model"]).lower().startswith("deepseek"):
        raise RuntimeError("东京服务返回的数据未通过定价对话检查。")
    return answer["model"]


def restart():
    subprocess.run(["systemctl", "restart", UNIT], check=True, timeout=40)


def main():
    if os.geteuid() != 0 or not sys.stdin.isatty():
        raise RuntimeError("请在东京服务器的交互式 SSH 窗口运行。")
    if not (ROOT / "backend/gpt_dialogue.py").is_file() or not CREDENTIAL.is_file():
        raise RuntimeError("未找到现有定价服务或凭据文件。")
    sys.path.insert(0, str(ROOT))
    from backend import gpt_dialogue as gpt

    os.umask(0o077)
    with (CREDENTIAL.parent / ".model-key.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        model = model_name(gpt.MODEL)
        key = getpass.getpass("New OpenAI API key (hidden), then press Enter: ").strip()
        if not key or not key.isascii() or len(key) > 1024 or any(c.isspace() or not c.isprintable() for c in key):
            raise RuntimeError("新密钥为空或格式有误。")
        print("正在用新密钥试问定价模型 " + model + " …", flush=True)
        try:
            _, _, _, reported = gpt.request_tool({}, [], PROMPT, (key, model, "https://api.openai.com/v1"))
        except gpt.ProviderError as error:
            status = re.search(r"HTTP (\d{3})", str(error))
            code = status.group(1) if status else ""
            hints = {"401": "密钥未通过认证。", "403": "当前项目没有该请求的权限。",
                     "404": "请核对该项目的模型访问权限。", "429": "请核对 API 余额与调用限额。",
                     "400": "请核对模型和定价工具参数。"}
            raise RuntimeError("OpenAI 测试未通过" + ("，HTTP " + code if code else "") + "。"
                               + hints.get(code, "请检查东京服务器到 OpenAI 的连接或模型响应。")
                               + "现有密钥仍在使用。") from None
        print("OpenAI 定价请求通过，返回模型 " + str(reported), flush=True)
        previous = CREDENTIAL.read_bytes()
        atomic_write(CREDENTIAL, key.encode("ascii"))
        try:
            restart()
            answer = test_gateway()
        except BaseException:
            atomic_write(CREDENTIAL, previous)
            restart()
            print("服务复测未完成，已恢复原密钥。", flush=True)
            raise
        print("东京定价服务已用新密钥实际回答，模型：" + str(answer), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
