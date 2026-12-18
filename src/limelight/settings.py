from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SETTINGS_FILENAME = "limelight-setting.json"
# What the app itself writes, kept apart from limelight-setting.json, which
# the reader writes by hand and may keep in a working folder.
APP_SETTINGS_FILENAME = "app-settings.json"


def config_dir() -> Path:
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        return Path(appdata) / "limelight" if appdata else Path.home() / "AppData" / "Roaming" / "limelight"
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg_config_home) if xdg_config_home else Path.home() / ".config") / "limelight"


def _settings_search_paths() -> list[Path]:
    return [Path.cwd() / SETTINGS_FILENAME, config_dir() / SETTINGS_FILENAME, Path.home() / SETTINGS_FILENAME]


def load_settings() -> dict[str, Any]:
    for path in _settings_search_paths():
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _app_settings_path() -> Path:
    return config_dir() / APP_SETTINGS_FILENAME


def load_app_settings() -> dict[str, Any]:
    path = _app_settings_path()
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def save_app_settings(settings: dict[str, Any]) -> None:
    path = _app_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".json.part")
    partial.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    os.replace(partial, path)


# Before seriessource: the hosts the reader allowed or blocked were kept
# here, as {"downloadHosts": {"allowed": [...], "blocked": [...]}} (and,
# before that, "trustedDownloadHosts": [...]). Now every tool of this user
# shares seriessource's hosts.json; `migrate_host_decisions` moves them
# there once.
_OLD_HOST_KEYS = ("downloadHosts", "trustedDownloadHosts")


def migrate_host_decisions() -> None:
    """Moves the hosts app-settings.json remembers into seriessource's
    hosts.json (`ss.downloads.decide`), once: they are removed from here as
    they are moved. A decision hosts.json already has is kept."""
    settings = load_app_settings()
    if not any(key in settings for key in _OLD_HOST_KEYS):
        return
    import seriessource as ss

    hosts = settings.get("downloadHosts") if isinstance(settings.get("downloadHosts"), dict) else {}
    trusted = settings.get("trustedDownloadHosts")
    allowed = [*(hosts.get("allowed") or []), *(trusted if isinstance(trusted, list) else [])]
    blocked = list(hosts.get("blocked") or [])
    from seriessource._web import normalize_host

    known = set(ss.downloads.decisions())
    # Blocked first: a host in both lists was blocked. Hosts compare as
    # hosts.json keeps them ("Example.org." is example.org).
    for decision, listed in (("block", blocked), ("allow", allowed)):
        for host in listed:
            name = normalize_host(host) if isinstance(host, str) else None
            if name is None or name in known:
                continue  # not a host, or decided already
            ss.downloads.decide(name, decision)
            known.add(name)
    for key in _OLD_HOST_KEYS:
        settings.pop(key, None)
    save_app_settings(settings)
