"""Build the files published by the team's windows-updates branch."""
import argparse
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
    files = sorted(REQUIRED | {p.relative_to(source).as_posix() for p in (source / "backend").rglob("*.py")})
    target = output / f"pricepilot-{version}.zip"
    with zipfile.ZipFile(target, "w") as archive:
        for file in files:
            info = zipfile.ZipInfo(file, date_time=(2026,1,1,0,0,0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, (source / file).read_bytes())
    payload = target.read_bytes()
    manifest = validate({"format":1,"version":version,"notes":notes,"bytes":len(payload),"sha256":hashlib.sha256(payload).hexdigest()})
    (output / "windows.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n",encoding="utf-8")
    return manifest

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--notes", required=True)
    args = parser.parse_args()
    build(ROOT, ROOT.parent / "updates", args.notes)
