"""Build the files published by the team's windows-updates branch."""
import argparse
import base64
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from windows_update import REQUIRED, validate

def build(source, output, notes):
    version = (source / "VERSION").read_text("ascii").strip()
    output.mkdir(parents=True, exist_ok=True)
    files = {name: (source / name).read_bytes() for name in REQUIRED}
    files.update({p.relative_to(source).as_posix(): p.read_bytes() for p in (source / "backend").rglob("*.py")})
    # Installed updaters only accept Python modules in backend/ as extra files.
    icon = (source / "windows" / "pricepilot.ico").read_bytes()
    files["backend/windows_icon_asset.py"] = b'ICON_BASE64 = "' + base64.b64encode(icon) + b'"\n'
    target = output / f"pricepilot-{version}.zip"
    with zipfile.ZipFile(target, "w") as archive:
        for file, content in sorted(files.items()):
            info = zipfile.ZipInfo(file, date_time=(2026,1,1,0,0,0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    payload = target.read_bytes()
    manifest = validate({"format":1,"version":version,"notes":notes,"bytes":len(payload),"sha256":hashlib.sha256(payload).hexdigest()})
    (output / "windows.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n",encoding="utf-8")
    return manifest

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--notes", required=True)
    args = parser.parse_args()
    build(ROOT, ROOT.parent / "updates", args.notes)
