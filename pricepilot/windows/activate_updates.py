"""Enable the Windows update channel in an already installed native PricePilot."""
import filecmp
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

source = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(source))
from windows_update import install, validate

def activate(installation, data):
    app = installation / "app"
    entry = app / "main.pyw"
    if not all(p.is_file() for p in (installation / "PricePilot.exe", installation / "runtime" / "python.exe",
                                      entry, app / "native_host.py", app / "backend" / "agent_orchestrator.py")):
        raise ValueError("The installed Windows pricing app was not found.")
    feed = source.parent / "updates"
    manifest = validate(json.loads((feed / "windows.json").read_text("utf-8")))
    install(data / "updates" / "versions", manifest, (feed / ("pricepilot-"+manifest["version"]+".zip")).read_bytes())
    loader = source / "windows" / "main.pyw"
    if filecmp.cmp(entry, loader, shallow=False):
        return
    if (app / "VERSION").is_file():
        raise ValueError("This installation already has an update loader. Open Settings in the application.")
    old = app / "main-before-updates.pyw"
    # Stage both writes in the destination directory so interruption never truncates the old launcher.
    if not old.exists():
        with tempfile.NamedTemporaryFile(dir=app, delete=False) as tmp:
            tmp.write(entry.read_bytes())
        os.replace(tmp.name, old)
    with tempfile.NamedTemporaryFile(dir=app, delete=False) as tmp:
        tmp.write(loader.read_bytes())
    os.replace(tmp.name, entry)

if __name__ == "__main__":
    activate(Path(sys.argv[1]), Path(os.environ["LOCALAPPDATA"]) / "PricePilot-Agent")
