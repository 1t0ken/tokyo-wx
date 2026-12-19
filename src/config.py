"""Configuration loader for Tokyo Snow Watch."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load YAML configuration and resolve project-relative paths & env overrides."""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    root = path.resolve().parent
    paths = cfg.setdefault("paths", {})
    for key in ("data_dir", "output_dir", "state_file", "alerts_log"):
        if key in paths and not os.path.isabs(paths[key]):
            paths[key] = str((root / paths[key]).resolve())

    # Allow environment variable override for webhook URL
    env_webhook = os.environ.get("SNOW_WATCH_WEBHOOK_URL")
    if env_webhook:
        cfg.setdefault("notifications", {})["webhook_url"] = env_webhook

    cfg["_project_root"] = str(root)
    return cfg
