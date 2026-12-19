from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .errors import LimelightError

SETTINGS_FILENAME = "limelight-setting.json"


def config_dir() -> Path:
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        return Path(appdata) / "limelight" if appdata else Path.home() / "AppData" / "Roaming" / "limelight"
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg_config_home) if xdg_config_home else Path.home() / ".config") / "limelight"


def settings_path() -> Path:
    """The settings file: `limelight-setting.json` in the user's config folder."""
    return config_dir() / SETTINGS_FILENAME


def load_settings() -> dict[str, Any]:
    """The settings file's object, or {} when there is none; one that is not
    a JSON object raises (LimelightError)."""
    path = settings_path()
    if not path.is_file():
        return {}
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise LimelightError(f"{path} is not JSON: {error}") from None
    if not isinstance(settings, dict):
        raise LimelightError(f"{path} holds {type(settings).__name__}, not an object of settings")
    return settings
