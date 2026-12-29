"""Persistência e utilidades locais."""
import json
import os
import re
from datetime import datetime
from pathlib import Path

DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "share"))) / "EduCam"
DEFAULT_CAMERA = {"name": "EYEPLUS • Escritório", "host": "192.168.1.77", "port": 554,
                  "path": "/0/av0", "user": "admin", "onvif_port": 80, "profile": "Profile_1"}

def ensure_data():
    for folder in ("capturas", "gravacoes"):
        (DATA / folder).mkdir(parents=True, exist_ok=True)

def load_cameras():
    try:
        cameras = json.loads((DATA / "cameras.json").read_text(encoding="utf-8"))
        if isinstance(cameras, list) and all(isinstance(c, dict) and c.get("name") and c.get("host") for c in cameras):
            return [{k:v for k,v in c.items() if k != "password"} for c in cameras]
    except (OSError, ValueError):
        pass
    return [DEFAULT_CAMERA.copy()]

def save_cameras(cameras):
    ensure_data()
    tmp = DATA / "cameras.tmp"
    tmp.write_text(json.dumps([{k:v for k,v in c.items() if k != "password"} for c in cameras],
                              indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DATA / "cameras.json")

def media_path(category, name, ext):
    ensure_data()
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", name).strip("_")[:45] or "camera"
    return DATA / category / (datetime.now().strftime("%Y%m%d_%H%M%S_%f") + "_" + safe + "." + ext)

def open_folder(path):
    import subprocess, sys
    if os.name == "nt":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
