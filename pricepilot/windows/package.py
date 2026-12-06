"""Assemble a Windows x64 application using pinned upstream binary distributions."""
import argparse
import hashlib
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

PYTHON_URL = "https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip"
PYTHON_HASH = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"
WHEEL_HASH = "7b3d6e7e089771529faea6aaf12d31883eb95800304bdb4962e194a8671ce296"

def download_verified(path, url, sha):
    if not path.exists():
        with urllib.request.urlopen(url, timeout=120) as source, path.open("wb") as out:
            shutil.copyfileobj(source, out)
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        raise RuntimeError("Unexpected checksum for "+path.name)

def main():
    parser=argparse.ArgumentParser()
    for flag in ("launcher","out","cache"):
        parser.add_argument("--"+flag,type=Path,required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    out=args.out; out.mkdir(parents=True)
    args.cache.mkdir(parents=True,exist_ok=True)
    runtime=out/"runtime"; runtime.mkdir()
    app=out/"app"; app.mkdir()
    py=args.cache/"python314-embed.zip"
    download_verified(py,PYTHON_URL,PYTHON_HASH)
    wheel=args.cache/"webviewpy-1.5.1-py3-none-any.whl"
    url=""
    if not wheel.exists():
        metadata=json.load(urllib.request.urlopen("https://pypi.org/pypi/webviewpy/1.5.1/json",timeout=60))
        url=next(i["url"] for i in metadata["urls"] if i["digests"]["sha256"]==WHEEL_HASH)
    download_verified(wheel,url,WHEEL_HASH)
    with zipfile.ZipFile(py) as z: z.extractall(runtime)
    (runtime/"python314._pth").write_text("python314.zip\n.\n../app\n",encoding="ascii")
    with zipfile.ZipFile(wheel) as z:
        for name in ("webviewpy/__init__.py","webviewpy/__version__.py","webviewpy/platform/win32/x64/webview.dll","webviewpy-1.5.1.dist-info/LICENSE"):
            z.extract(name,app)
    shutil.copyfile(args.launcher,out/"PricePilot.exe")
    for name in ("main.pyw","pricepilot.ico"):
        shutil.copyfile(root/"windows"/name,app/name)
    for name in ("VERSION", "native_host.py", "desktop_window.py", "windows_update.py"):
        shutil.copyfile(root/name, app/name)
    shutil.copytree(root/"backend",app/"backend",ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    (app/"frontend").mkdir()
    shutil.copyfile(root/"frontend/ui-v1.html",app/"frontend/ui-v1.html")

if __name__=="__main__":
    import subprocess
    import sys
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_windows_branding.py", "-v"],
                   cwd=Path(__file__).resolve().parents[1], check=True)
    main()
