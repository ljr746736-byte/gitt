"""Sign the prepared Android update on its original release computer."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from tkinter import Tk, filedialog

REPO = "ljr746736-byte/gitt"
SIGNER = "2d1b14a826a337f7f02ca897d868d6ec514f92e085a03b36feaa4589c28dce4e"


def select_file(title, patterns):
    root = Tk()
    root.withdraw()
    try:
        path = filedialog.askopenfilename(title=title, filetypes=patterns)
    finally:
        root.destroy()
    if not path:
        raise SystemExit("已取消。")
    return Path(path)


def main():
    directory = Path(__file__).resolve().parent
    unsigned = list(directory.glob("PricePilot-*-for-signing.apk"))
    apk = unsigned[0] if len(unsigned) == 1 else select_file("选择待签名 APK", [("APK", "*.apk")])
    version = re.fullmatch(r"PricePilot-(\d+\.\d+\.\d+)-for-signing\.apk", apk.name)
    if not version:
        raise SystemExit("请选择待签名包 PricePilot-版本-for-signing.apk。")
    version = version[1]
    digest = apk.with_name("SHA256.txt")
    if not digest.is_file() or hashlib.sha256(apk.read_bytes()).hexdigest() != digest.read_text("ascii").split()[0]:
        raise SystemExit("待签名 APK 校验失败，请重新取得完整签名包。")
    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or
               (Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk"))
    jars = list((sdk / "build-tools").glob("*/lib/apksigner.jar"))
    jar = max(jars, key=lambda f: tuple(map(int, re.findall(r"\d+", f.parents[1].name)))) if jars else select_file(
        "选择 Android SDK build-tools 里的 apksigner.jar", [("apksigner.jar", "apksigner.jar")])
    java = shutil.which("java") or Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Android/Android Studio/jbr/bin/java.exe"
    store = os.environ.get("PRICEPILOT_KEYSTORE") or str(select_file(
        "选择给安卓 1.7.11 签名的原密钥库", [("签名库", "*.jks *.keystore *.p12 *.pfx"), ("全部文件", "*.*")]))
    signed = apk.with_name(f"PricePilot-{version}-Android-Release.apk")
    cmd = [str(java), "-jar", str(jar)]
    with tempfile.TemporaryDirectory(dir=apk.parent) as tmp:
        output = Path(tmp) / signed.name
        flags = []
        if os.environ.get("PRICEPILOT_KEY_ALIAS"):
            flags += ["--ks-key-alias", os.environ["PRICEPILOT_KEY_ALIAS"]]
        for flag, var in [("--ks-pass", "PRICEPILOT_STORE_PASSWORD"), ("--key-pass", "PRICEPILOT_KEY_PASSWORD")]:
            if os.environ.get(var):
                flags += [flag, "env:" + var]
        print("请在本机输入原签名库密码。", flush=True)
        subprocess.run(cmd + ["sign", "--ks", store, *flags, "--out", str(output), str(apk)], check=True)
        verified = subprocess.check_output(cmd + ["verify", "--print-certs", str(output)], text=True)
        signers = re.findall(r"^Signer #\d+ certificate SHA-256 digest: ([a-fA-F0-9]+)$", verified, re.M)
        if [s.lower() for s in signers] != [SIGNER]:
            raise SystemExit("所选密钥与 1.7.11 的正式签名不符，请重新选择。")
        os.replace(output, signed)
    print("签名已核对，可覆盖升级原正式版。\n" + str(signed))
    # Only the signed public APK ever leaves this computer.
    gh = shutil.which("gh")
    if gh and "--publish" in sys.argv:
        tag = f"android-v{version}"
        metadata = json.loads(subprocess.check_output(
            [gh, "release", "view", tag, "-R", REPO, "--json", "isDraft,assets,databaseId"], text=True))
        if not metadata["isDraft"]:
            raise SystemExit("该版本不是待发布草稿，已保留本机签好的 APK。")
        subprocess.run([gh, "release", "upload", tag, str(signed), "-R", REPO, "--clobber"], check=True)
        remote = json.loads(subprocess.check_output([gh, "api", f"repos/{REPO}/releases/{metadata['databaseId']}"], text=True))
        if not any(a["name"] == signed.name and a.get("digest") == "sha256:"+hashlib.sha256(signed.read_bytes()).hexdigest()
                   for a in remote["assets"]):
            raise SystemExit("上传摘要尚未核对成功，发布仍为草稿。")
        for asset in metadata["assets"]:
            if asset["name"] == f"PricePilot-{version}-signing-kit.zip":
                subprocess.run([gh, "release", "delete-asset", tag, asset["name"], "-R", REPO, "--yes"], check=True)
        subprocess.run([gh, "release", "edit", tag, "-R", REPO, "--draft=false", "--latest"], check=True)
        print("安卓正式更新已发布。")
    elif "--publish" in sys.argv:
        print("这台电脑未安装 GitHub CLI。可以把上面刚签好的 APK 交给团队发布。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError) as error:
        print("签名或发布未完成。请核对本机 Android SDK、Java 和 GitHub 登录状态。", file=sys.stderr)
        sys.exit(1)
