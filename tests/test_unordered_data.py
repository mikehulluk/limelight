"""Data whose rows are not ordered along anything - a phase portrait, a cloud
of points, a summary - is a table without x (doc/seriessource.md, 7.2). A
figure still draws any column along any other: a line follows the rows in
order (a phase plot), a scatter places each row, whatever the table's x,
built with `Figure`, captured from matplotlib, or carried in a `.pfig`."""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pytest

from limelight import Figure, LimelightProject, csv_dataset, mpl_subplots, read_dataset, write_dataset
from limelight.app import LimelightRuntime
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import ScatterArtist

ANGLES = np.linspace(0.0, 4.0 * math.pi, 50)
A = np.cos(ANGLES)
B = np.sin(2.0 * ANGLES)


@pytest.fixture(autouse=True)
def _close():
    yield
    plt.close("all")


def _orbit(**x):
    return csv_dataset(id="orbit", arrays={"t": ANGLES.tolist(), "a": A.tolist(), "b": B.tolist()}, **x)


def _points(project: LimelightProject, folder: Path, figure_id: str) -> list[list[tuple[float, float]]]:
    project.write(folder)
    with open_limelight(folder) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets())
        runtime = LimelightRuntime(package, manifest)
        actions = runtime.figure_specs[figure_id]["axesSpecs"][0]["actions"]
        return [runtime.plot_series(action).points for action in actions]


def _zipped(x: np.ndarray, y: np.ndarray) -> list[tuple[float, float]]:
    return [(float(a), float(b)) for a, b in zip(x, y)]


def test_a_table_without_x_has_none(tmp_path: Path) -> None:
    assert _orbit().spec.tables[0].x is None


def test_a_phase_plot_follows_the_rows_of_a_table_without_x(tmp_path: Path) -> None:
    project = LimelightProject(title="t", authors=["Test"])
    project.add_figure(Figure.line(id="f", title="f", data=_orbit(), x="a", y=["b"]))
    [line] = _points(project, tmp_path / "pkg.llf", "f")
    assert line == _zipped(A, B)


def test_a_scatter_puts_any_column_on_either_axis(tmp_path: Path) -> None:
    project = LimelightProject(title="t", authors=["Test"])
    project.add_figure(Figure.line(id="f", title="f", data=_orbit(), x="a", y=[],
                                   scatter=[ScatterArtist(array="a", x="b")]))
    [scatter] = _points(project, tmp_path / "pkg.llf", "f")
    assert scatter == _zipped(B, A)


def test_a_table_with_x_may_be_drawn_along_another_column(tmp_path: Path) -> None:
    # The x column is a line's default x, never its only one.
    project = LimelightProject(title="t", authors=["Test"])
    project.add_figure(Figure.line(id="f", title="f", data=_orbit(x="t"), x="a", y=["b"],
                                   scatter=[ScatterArtist(array="t", x="b")]))
    line, scatter = _points(project, tmp_path / "pkg.llf", "f")
    assert line == _zipped(A, B)
    assert scatter == _zipped(B, ANGLES)


def test_captured_phase_plots_and_scatters_of_unordered_data(tmp_path: Path) -> None:
    fig, (phase, cloud) = mpl_subplots(1, 2)
    phase.plot(A, B, name="b", x_name="a")
    cloud.scatter(B, A)
    project = LimelightProject(title="t", authors=["Test"])
    project.add_figure(fig.configure(id="f", title="f"))
    [dataset] = project.datasets
    assert dataset.spec.tables[0].x is None
    project.write(tmp_path / "pkg.llf")
    with open_limelight(tmp_path / "pkg.llf") as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets())
        runtime = LimelightRuntime(package, manifest)
        [line], [scatter] = ([runtime.plot_series(action).points for action in axes["actions"]]
                             for axes in runtime.figure_specs["f"]["axesSpecs"])
    assert line == _zipped(A, B)
    assert scatter == _zipped(B, A)


def test_a_figure_package_carries_a_phase_plot_of_a_shared_dataset(tmp_path: Path) -> None:
    # Read from a file, the dataset is referred to, not copied; the plot is the same.
    path = write_dataset(_orbit(), tmp_path / "orbit.ssrec")
    orbit = read_dataset(path)
    fig, ax = mpl_subplots()
    ax.plot(orbit["a"], orbit["b"])
    package = fig.configure(id="phase", title="Phase").write_pfig(tmp_path / "phase.pfig")
    project = LimelightProject(title="t", authors=["Test"])
    project.add_dataset(path)
    project.add_figure_package(package)
    [line] = _points(project, tmp_path / "pkg.llf", "phase")
    assert line == _zipped(A, B)


def test_an_x_column_never_goes_back(tmp_path: Path) -> None:
    # Unordered values are not an x: refused when the dataset is made, not drawn as nonsense.
    with pytest.raises(Exception, match="decrease"):
        _orbit(x="a")
