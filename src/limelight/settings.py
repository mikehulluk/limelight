from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .reader import LimelightError

SETTINGS_FILENAME = "limelight-setting.json"


def config_dir() -> Path:
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        return Path(appdata) / "limelight" if appdata else Path.home() / "AppData" / "Roaming" / "limelight"
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg_config_home) if xdg_config_home else Path.home() / ".config") / "limelight"


def _settings_search_paths() -> list[Path]:
    return [Path.cwd() / SETTINGS_FILENAME, config_dir() / SETTINGS_FILENAME, Path.home() / SETTINGS_FILENAME]


def load_settings() -> dict[str, Any]:
    """The first limelight-setting.json found, or {} when there is none; one
    that is not a JSON object raises."""
    for path in _settings_search_paths():
        if path.is_file():
            try:
                settings = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as error:
                raise LimelightError(f"{path} is not JSON: {error}") from None
            if not isinstance(settings, dict):
                raise LimelightError(f"{path} holds {type(settings).__name__}, not an object of settings")
            return settings
    return {}
