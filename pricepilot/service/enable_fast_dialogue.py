"""Install fast text routing on an existing PricePilot operator server."""
import fcntl
import getpass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, Request, build_opener, urlopen
import uuid

REVISION = "ea7acf0130f3ecbf137c4963092ea85e96c2750a"
DIGEST = "b4d094968ad2862a81144affd2babbf46077ef1ff73074ec322f13efb6c4ec9f"
SOURCE = f"https://raw.githubusercontent.com/ljr746736-byte/gitt/{REVISION}/pricepilot/backend/gpt_dialogue.py"
ROOT = Path("/opt/pricepilot-managed")
ADAPTER = ROOT / "backend/gpt_dialogue.py"
SECRETS = Path("/etc/pricepilot-managed")
DS_KEY = SECRETS / "DEEPSEEK_API_KEY"
UNIT = "pricepilot-managed.service"
DROPIN = Path("/etc/systemd/system") / (UNIT + ".d") / "40-deepseek.conf"
QUESTION = "新进一批水杯，试卖第一天应该记录什么？"


def replace(path, data, mode):
    if data is None:
        path.unlink(missing_ok=True)
        return
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fchmod(file.fileno(), mode)
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def restart():
    subprocess.run(["systemctl", "daemon-reload"], check=True, timeout=25)
    subprocess.run(["systemctl", "restart", UNIT], check=True, timeout=40)


def check_active(uses_flash):
    http = build_opener(ProxyHandler({}))
    base = "http://127.0.0.1:8879/pricing/v1/"
    for _ in range(25):
        try:
            with http.open(base+"health",timeout=2) as response:
                if json.load(response).get("model_configured"):
                    break
        except (ValueError,OSError):
            pass
        time.sleep(.4)
    else:
        raise RuntimeError("东京服务未就绪")
    request = Request(base+"dialogue", data=json.dumps({"product":{},"history":[],"message":QUESTION}).encode(),
                      headers={"Content-Type":"application/json","X-PricePilot-Install":uuid.uuid4().hex})
    start=time.monotonic()
    with http.open(request,timeout=35) as response:
        result=json.load(response)["value"]
    seconds=time.monotonic()-start
    model=result.get("model","")
    if not model or not isinstance(result.get("changes"),list) or model.lower().startswith("deepseek") != uses_flash:
        raise RuntimeError("验证时没有收到所选服务商的定价答复")
    return model,seconds


def main():
    if os.geteuid() or not sys.stdin.isatty() or not ADAPTER.is_file():
        raise RuntimeError("请在已部署 PricePilot 的东京服务器终端运行。")
    with urlopen(SOURCE, timeout=18) as response:
        source=response.read(100000)
    if hashlib.sha256(source).hexdigest()!=DIGEST:
        raise RuntimeError("发布文件校验失败。")
    with (SECRETS/".model-key.lock").open("a") as lock, tempfile.TemporaryDirectory() as temp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        print("有 DeepSeek 密钥就粘贴；没有可直接回车，先启用快速 GPT。输入不会显示。", flush=True)
        key=getpass.getpass("DeepSeek API key (optional): ").strip()
        if key and (len(key)>1024 or not key.isascii() or any(c.isspace() or not c.isprintable() for c in key)):
            raise RuntimeError("密钥格式有误。")
        existing=DS_KEY.read_text().strip() if DS_KEY.exists() else ""
        selected=key or existing
        stage=Path(temp)/"gpt_dialogue.py"
        stage.write_bytes(source)
        sys.path.insert(0,str(ROOT))
        spec=importlib.util.spec_from_file_location("pricepilot_candidate",stage)
        candidate=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(candidate)
        gpt_name=candidate.MODEL
        pid=subprocess.check_output(["systemctl","show","-p","MainPID","--value",UNIT],text=True).strip()
        if pid.isdigit() and int(pid)>0:
            for entry in Path("/proc",pid,"environ").read_bytes().split(b"\x00"):
                if entry.startswith(b"OPENAI_MODEL="):
                    gpt_name=entry.split(b"=",1)[1].decode() or gpt_name
        credentials=(selected,candidate.DEEPSEEK_MODEL,candidate.DEEPSEEK_ORIGIN) if selected else (
            (SECRETS/"OPENAI_API_KEY").read_text().strip(),gpt_name,"https://api.openai.com/v1")
        print("在切换前实际试问定价模型…",flush=True)
        try:
            _,_,_,model=candidate._provider_tool({},[],QUESTION,credentials,{},True)
        except candidate.ProviderError as exc:
            raise RuntimeError(str(exc)+" 尚未切换服务。") from None
        if not model or model.lower().startswith("deepseek")!=bool(selected):
            raise RuntimeError("试问返回的模型与所选供应商不一致。")
        DROPIN.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
        writes=[(ADAPTER,source,0o644)]
        if selected:
            writes.extend([(DS_KEY,selected.encode(),0o600),(DROPIN,("[Service]\nLoadCredential=DEEPSEEK_API_KEY:"+str(DS_KEY)+"\n").encode(),0o644)])
        previous=[(p,p.read_bytes() if p.exists() else None,(p.stat().st_mode&0o777) if p.exists() else mode) for p,_,mode in writes]
        try:
            for path,data,mode in writes: replace(path,data,mode)
            restart()
            name,seconds=check_active(bool(selected))
        except BaseException:
            for path,data,mode in previous: replace(path,data,mode)
            restart()
            print("快速服务复测失败，已恢复原配置。",file=sys.stderr)
            raise
        print(f"东京服务实际应答：{name}，本次用时 {seconds:.1f} 秒。")

if __name__=="__main__":
    try: main()
    except (OSError,RuntimeError,ValueError,KeyError,subprocess.SubprocessError) as error:
        sys.exit(str(error))
