from __future__ import annotations

from pathlib import Path

import pytest
import seriessource as ss

from limelight.cachefolder import resolve_cache_folder


def test_the_env_var_names_the_cache_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMELIGHT_CACHE_FOLDER", str(tmp_path / "env-dir"))

    result = resolve_cache_folder()

    assert result == (tmp_path / "env-dir").resolve()
    assert result.is_dir()


def test_else_it_is_limelight_in_the_users_cache_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIMELIGHT_CACHE_FOLDER", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-app-data"))

    result = resolve_cache_folder()

    assert result == ss.user_cache_folder() / "limelight"
    assert result.is_dir()
