"""Run the README's Python, block after block, as a reader would.

Blocks fenced ```python run in order, in one namespace, in an empty folder
holding the HDF5 file they name (`recording.h5`); blocks fenced ```py are
fragments (SCons files, a build step's script) and are not run. The package
the first block writes is then verified and set as a PDF, as the README's
commands do."""

from __future__ import annotations

import re
from pathlib import Path

import h5py
import numpy as np
import pytest

from limelight import cli

README = Path(__file__).resolve().parents[1] / "README.md"


def _recording(path: Path) -> None:
    rows = 50
    status = np.zeros((rows, 3), dtype=np.int8)
    status[10:13, 0] = 1
    status[::10, 1] = 2
    with h5py.File(path, "w") as h5:
        h5["v"] = np.sin(np.linspace(0.0, 6.0, rows))
        h5["values"] = np.arange(rows * 3, dtype=float).reshape(rows, 3)
        h5["status"] = status


def test_readme_code_runs(tmp_path: Path, monkeypatch, capsys) -> None:
    blocks = re.findall(r"^```python\n(.*?)^```", README.read_text(encoding="utf-8"), flags=re.MULTILINE | re.DOTALL)
    assert len(blocks) >= 3
    monkeypatch.chdir(tmp_path)
    _recording(tmp_path / "recording.h5")
    namespace: dict[str, object] = {}
    for number, block in enumerate(blocks, start=1):
        exec(compile(block, f"README.md, block {number}", "exec"), namespace)

    assert cli.main(["verify", "minimal.limelight"]) == 0
    pytest.importorskip("PySide6")
    pytest.importorskip("typst")
    capsys.readouterr()
    assert cli.main(["pdf", "minimal.limelight"]) == 0
    assert (tmp_path / "minimal.pdf").read_bytes().startswith(b"%PDF")
