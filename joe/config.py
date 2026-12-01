import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_config(path=None):
    path = Path(path or os.environ.get("JOE_CONFIG", ROOT / "config.yaml"))
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg.setdefault("safety", {})
    cfg.setdefault("sites", {})
    cfg.setdefault("targets", {})
    cfg.setdefault("companies", [])
    return cfg


def db_path():
    return Path(os.environ.get("JOE_DB", ROOT / "data" / "joe.sqlite3"))
