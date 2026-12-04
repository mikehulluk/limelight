"""The helpers a report's build steps use."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from limelight.build import output_path, run_here


def test_a_step_works_from_its_own_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    step = tmp_path / "example" / "build_report.py"
    step.parent.mkdir()
    step.write_text("")
    assert run_here(step) == step.parent
    assert Path(os.getcwd()) == step.parent


def test_the_output_is_the_path_given_else_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["build_report.py"])
    assert output_path("_build/report.limelight") == "_build/report.limelight"
    monkeypatch.setattr("sys.argv", ["build_report.py", "/out/report.limelight"])
    assert output_path("_build/report.limelight") == "/out/report.limelight"
    monkeypatch.setattr("sys.argv", ["build_report.py", "a", "b"])
    with pytest.raises(SystemExit, match="at most one argument"):
        output_path("_build/report.limelight")
