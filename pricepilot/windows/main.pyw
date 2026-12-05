"""Stable entry point for existing shortcuts. Select only complete desktop payloads."""
import ctypes
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path

def main():
    base = Path(__file__).resolve().parent
    versions = Path(os.environ["LOCALAPPDATA"]) / "PricePilot-Agent" / "updates" / "versions"
    base_version = (base / "VERSION").read_text("ascii").strip() if (base / "VERSION").exists() else "0.0.0"
    def key(version):
        return tuple(map(int, version.split(".")))
    candidates = [p for p in versions.glob("*") if re.fullmatch(r"(?:0|[1-9]\d{0,3})(?:\.(?:0|[1-9]\d{0,3})){2}", p.name)
                  and (p / ".digest").is_file() and not (p / ".failed").exists() and key(p.name) > key(base_version)]
    root = max(candidates, key=lambda p:key(p.name), default=base)
    sys.path.insert(0,str(root))
    entry = root / "desktop_window.py"
    if root == base and not entry.exists():
        entry = base / "main-before-updates.pyw"
    try:
        runpy.run_path(str(entry), init_globals={"PRICEPILOT_INSTALL": base.parent}, run_name="__main__")
    except Exception:
        if root == base:
            raise
        (root / ".failed").touch()
        ctypes.windll.user32.MessageBoxW(None, "新版启动失败，将重新打开上一个可用版本。", "定价AI", 0x30)
        subprocess.Popen([str(base.parent / "PricePilot.exe")])

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, str(exc), "定价AI启动失败", 0x10)
