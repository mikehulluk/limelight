"""Large series a captured figure draws, in a report: a dataset two figures
plot is added once. Capturing large series is pfig.mpl's, tested there
(pfig/tests/test_mpl_capture_large.py)."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import h5py
import matplotlib.pyplot as plt
import numpy as np
import pytest

from limelight import hdf_column, hdf_dataset, LimelightProject, mpl_subplots

N = 5_000


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    yield
    plt.close("all")


def _recording(tmp_path: Path) -> Path:
    path = tmp_path / "rec.h5"
    with h5py.File(path, "w") as handle:
        handle["/t"] = np.linspace(0.0, 100.0, N)
        handle["/v"] = np.sin(np.linspace(0.0, 60.0, N))
    return path


def test_two_figures_plotting_one_dataset_add_it_once(tmp_path: Path) -> None:
    source = hdf_dataset(id="rec", hdf5_path=_recording(tmp_path), columns=[hdf_column("v", "/v")])
    project = LimelightProject(title="T", authors=["Test"])
    for figure_id in ("a", "b"):
        fig, ax = mpl_subplots()
        ax.series(source, "v")
        project.add_figure(fig.configure(id=figure_id, title=figure_id))
    assert [dataset.id for dataset in project.datasets] == ["rec"]
