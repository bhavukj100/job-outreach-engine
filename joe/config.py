import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_env(path=None):
    """Read KEY=value lines from .env (git-ignored) into the environment. Values are never printed or logged."""
    p = Path(path or ROOT / ".env")
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_env(path=None):
    """Read KEY=VALUE lines from .env (gitignored, written by Bhavuk). Never printed, never committed."""
    p = Path(path or ROOT / ".env")
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_config(path=None):
    load_env()
    load_env()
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
