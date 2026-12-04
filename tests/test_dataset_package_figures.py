"""Figures that plot a dataset package's columns refer to it rather than copying it."""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import h5py
import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")

from limelight import mpl_capture
from limelight.dataset_package import read_dataset_package, write_dataset_package
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import (
    Index,
    LimelightProject,
    array,
    csv_dataset,
    hdf_array,
    hdf_dataset,
)

N = 40


def _package(tmp_path: Path, *, dataset_id: str = "simulation", scale: float = 1.0, name: str | None = None) -> Path:
    time = np.linspace(0.0, 10.0, N)
    source = csv_dataset(
        id=dataset_id,
        arrays={
            "time": array(time.tolist(), dtype="double", label="Time", unit="cycles"),
            "prey": array((np.sin(time) * scale + 5).tolist(), dtype="double"),
            "predator": array((np.cos(time) * scale + 3).tolist(), dtype="double"),
            "weight": array(np.linspace(1, 5, N).tolist(), dtype="double"),
        },
        index=Index.irregular_index_array(coordinate_array="time", unit="cycles"),
    )
    return write_dataset_package(source, tmp_path / (name or f"{dataset_id}.lldsf"), overwrite=True)


def _report(*dataset_packages: Path) -> LimelightProject:
    project = LimelightProject(title="report", authors=["Test"])
    for package in dataset_packages:
        project.add_dataset_package(package)
    return project


def _written(project: LimelightProject, path: Path) -> dict:
    with open_limelight(project.write(path)) as package:
        manifest = package.manifest_json()
    validate_manifest_semantics(manifest)
    return manifest


def _populations(simulation) -> mpl_capture.CapturingFigure:
    fig, ax = mpl_capture.subplots()
    ax.plot(simulation["time"], simulation["prey"], label="Prey")
    ax.plot(simulation["time"], simulation["predator"], label="Predator")
    return fig.configure(id="populations", title="Populations")


def _manifest(figure_package: Path) -> dict:
    return json.loads((figure_package / "manifest.json").read_text())


# --- binding --------------------------------------------------------------------


def test_a_line_from_a_package_refers_to_it(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    fig = _populations(simulation)
    project = _report(simulation.path)
    spec = project.add_figure(fig)
    (panel,) = spec.panels
    assert [(line.data, line.array, line.x) for line in panel.lines] == [
        ("simulation", "prey", "time"),
        ("simulation", "predator", "time"),
    ]
    assert [dataset.id for dataset in project.datasets] == ["simulation"]
    assert fig.dataset.columns == {}
    manifest = _written(project, tmp_path / "report.llf")
    assert [source["id"] for source in manifest["sources"]] == ["simulation"]


def test_a_column_plotted_alone_is_drawn_against_its_coordinate_column(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    fig, ax = mpl_capture.subplots()
    ax.plot(simulation["prey"])
    project = _report(simulation.path)
    (line,) = project.add_figure(fig.configure(id="alone", title="Alone")).panels[0].lines
    assert (line.data, line.array, line.x) == ("simulation", "prey", "time")


def test_a_regular_index_column_plots_against_its_index(tmp_path: Path) -> None:
    source = csv_dataset(id="monthly", arrays={"v": array([1.0, 4.0, 2.0], dtype="double")}, index=Index.regular_int(0, 1))
    monthly = read_dataset_package(write_dataset_package(source, tmp_path / "monthly.lldsf"))
    fig, ax = mpl_capture.subplots()
    ax.plot(monthly["v"])
    project = _report(monthly.path)
    (line,) = project.add_figure(fig.configure(id="m", title="Monthly")).panels[0].lines
    assert (line.data, line.array, line.x) == ("monthly", "v", None)
    assert fig.dataset.columns == {}
    _written(project, tmp_path / "report.llf")


def test_an_hdf_package_is_plotted_as_a_series(tmp_path: Path) -> None:
    h5 = tmp_path / "rec.h5"
    with h5py.File(h5, "w") as handle:
        handle["/v"] = np.arange(N, dtype=float)
    source = hdf_dataset(id="recording", hdf5_path=h5, y_arrays=[hdf_array("v", "/v")], index=Index.regular_int(0, 1))
    recording = read_dataset_package(write_dataset_package(source, tmp_path / "rec.lldsf"))
    _, ax = mpl_capture.subplots()
    with pytest.raises(ValueError, match=r"ax.series\(package.source, 'v'\)"):
        ax.plot(recording["v"])

    fig, ax = mpl_capture.subplots()
    ax.series(recording.source, "v")
    project = _report(recording.path)
    project.add_figure(fig.configure(id="rec", title="Recording"))
    assert [source.id for source in project.hdf_datasets] == ["recording"]
    _written(project, tmp_path / "report.llf")


def test_a_line_may_take_its_x_from_a_second_package(tmp_path: Path) -> None:
    first = read_dataset_package(_package(tmp_path, dataset_id="first"))
    second = read_dataset_package(_package(tmp_path, dataset_id="second", scale=2.0))
    fig, ax = mpl_capture.subplots()
    ax.plot(first["prey"], second["prey"], label="Second against first")
    project = _report(first.path, second.path)
    (line,) = project.add_figure(fig.configure(id="phase", title="Phase")).panels[0].lines
    assert (line.data, line.array, line.x_data, line.x) == ("second", "prey", "first", "prey")
    _written(project, tmp_path / "report.llf")


def test_two_packages_columns_of_one_name_get_their_own_artists(tmp_path: Path) -> None:
    first = read_dataset_package(_package(tmp_path, dataset_id="first"))
    second = read_dataset_package(_package(tmp_path, dataset_id="second", scale=2.0))
    fig, ax = mpl_capture.subplots()
    ax.plot(first["time"], first["prey"], label="First")
    ax.plot(second["time"], second["prey"], label="Second")
    project = _report(first.path, second.path)
    lines = project.add_figure(fig.configure(id="both", title="Both")).panels[0].lines
    assert [line.id for line in lines] == [None, "second-prey-line"]
    _written(project, tmp_path / "report.llf")


def test_a_scatter_binds_its_colour_and_size_from_the_same_package(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    fig, ax = mpl_capture.subplots()
    ax.scatter(simulation["prey"], simulation["predator"], c=simulation["weight"], s=simulation["weight"])
    project = _report(simulation.path)
    (scatter,) = project.add_figure(fig.configure(id="dots", title="Dots")).panels[0].scatters
    assert (scatter.data, scatter.array, scatter.x, scatter.color_by, scatter.size_by) == (
        "simulation", "predator", "prey", "weight", "weight"
    )
    _written(project, tmp_path / "report.llf")


def test_a_scatter_with_colour_computed_here_is_copied(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    fig, ax = mpl_capture.subplots()
    with pytest.warns(UserWarning, match="is copied into this figure"):
        ax.scatter(simulation["prey"], simulation["predator"], c=np.arange(N, dtype=float))
    project = _report(simulation.path)
    (scatter,) = project.add_figure(fig.configure(id="dots", title="Dots")).panels[0].scatters
    assert scatter.data in (None, "dots-data")
    assert "dots-data" in [dataset.id for dataset in project.datasets]
    _written(project, tmp_path / "report.llf")


def test_a_slice_is_copied_with_a_hint(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    fig, ax = mpl_capture.subplots()
    with pytest.warns(UserWarning, match="slice of column 'prey'.*set_xlim"):
        ax.plot(simulation["time"][5:], simulation["prey"][5:])
    project = _report(simulation.path)
    project.add_figure(fig.configure(id="part", title="Part"))
    assert sorted(dataset.id for dataset in project.datasets) == ["part-data", "simulation"]


def test_a_package_column_cannot_be_renamed(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    _, ax = mpl_capture.subplots()
    with pytest.raises(ValueError, match="already has its name"):
        ax.plot(simulation["time"], simulation["prey"], name="rabbits")


def test_a_large_package_column_is_not_written_again_as_a_series(tmp_path: Path) -> None:
    count = mpl_capture.LARGE_SERIES_POINTS
    source = csv_dataset(id="big", arrays={"v": array(np.arange(count, dtype=float).tolist(), dtype="double")})
    big = read_dataset_package(write_dataset_package(source, tmp_path / "big.lldsf"))
    fig, ax = mpl_capture.subplots()
    ax.plot(big["v"])
    project = _report(big.path)
    panel = project.add_figure(fig.configure(id="big-figure", title="Big")).panels[0]
    assert panel.time_series == [] and panel.lines[0].data == "big"
    assert project.hdf_datasets == []


def test_dates_from_a_package_make_a_time_axis(tmp_path: Path) -> None:
    source = csv_dataset(
        id="days",
        arrays={"day": array(["2024-01-01", "2024-01-02", "2024-01-03"], dtype="date"), "v": [1.0, 3.0, 2.0]},
        index=Index.irregular_index_array(coordinate_array="day"),
    )
    days = read_dataset_package(write_dataset_package(source, tmp_path / "days.lldsf"))
    fig, ax = mpl_capture.subplots()
    ax.plot(days["day"], days["v"])
    project = _report(days.path)
    panel = project.add_figure(fig.configure(id="daily", title="Daily")).panels[0]
    assert (panel.lines[0].data, panel.lines[0].x) == ("days", "day")
    assert panel.x_axis.render() == panel.x_axis.render() and "timeSeries" in panel.x_axis.render()
    assert fig.dataset.columns == {}


# --- adding the figure directly ---------------------------------------------------


def test_a_figure_needs_its_dataset_package_added_first(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    with pytest.raises(ValueError, match="add its dataset package first"):
        LimelightProject(title="r", authors=["a"]).add_figure(_populations(simulation))


def test_a_figure_drawn_from_other_data_is_stale(tmp_path: Path) -> None:
    old = read_dataset_package(_package(tmp_path, name="old.lldsf"))
    fig = _populations(old)
    newer = _package(tmp_path, scale=3.0, name="new.lldsf")
    with pytest.raises(ValueError, match="stale"):
        _report(newer).add_figure(fig)


# --- figure packages ------------------------------------------------------------


@pytest.mark.parametrize("suffix", [".pfigf", ".pfig"])
def test_a_figure_package_refers_to_its_dataset_package(tmp_path: Path, suffix: str) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    figure_package = _populations(simulation).write_pfig(tmp_path / f"populations{suffix}")
    if suffix == ".pfigf":
        manifest = _manifest(figure_package)
        assert manifest["files"] == []
        assert manifest["datasetReferences"] == [
            {"datasetId": "simulation", "dataSha256": simulation.data_sha256, "columns": ["predator", "prey", "time"]}
        ]

    project = _report(simulation.path)
    project.add_figure_package(figure_package)
    assert [dataset.id for dataset in project.datasets] == ["simulation"]
    manifest = _written(project, tmp_path / "report.llf")
    (figure,) = manifest["figures"]
    assert figure["id"] == "populations"


def test_two_figure_packages_share_one_dataset_package(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    populations = _populations(simulation).write_pfig(tmp_path / "populations.pfigf")
    fig, ax = mpl_capture.subplots()
    ax.plot(simulation["prey"], simulation["predator"], label="Trajectory")
    phase = fig.configure(id="phase", title="Phase").write_pfig(tmp_path / "phase.pfigf")

    project = _report(simulation.path)
    project.add_figure_package(populations)
    project.add_figure_package(phase)
    assert [dataset.id for dataset in project.datasets] == ["simulation"]
    manifest = _written(project, tmp_path / "report.llf")
    assert [figure["id"] for figure in manifest["figures"]] == ["populations", "phase"]


def test_adding_a_figure_package_checks_its_references(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    figure_package = _populations(simulation).write_pfig(tmp_path / "populations.pfigf")

    with pytest.raises(ValueError, match="add its dataset package first"):
        LimelightProject(title="r", authors=["a"]).add_figure_package(figure_package)

    declared = LimelightProject(title="r", authors=["a"])
    declared.add_dataset(csv_dataset(id="simulation", arrays={"time": [1.0], "prey": [1.0], "predator": [1.0]}))
    with pytest.raises(ValueError, match="declares a dataset of that id itself"):
        declared.add_figure_package(figure_package)

    rebuilt = _package(tmp_path, scale=3.0, name="rebuilt.lldsf")
    with pytest.raises(ValueError, match="stale"):
        _report(rebuilt).add_figure_package(figure_package)


def test_a_retitled_dataset_package_does_not_make_its_figures_stale(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    figure_package = _populations(simulation).write_pfig(tmp_path / "populations.pfigf")
    source = simulation.dataset
    source.title = "A better title"
    retitled = write_dataset_package(source, tmp_path / "retitled.lldsf")
    assert read_dataset_package(retitled).content_sha256 != simulation.content_sha256
    project = _report(retitled)
    project.add_figure_package(figure_package)


def test_a_tampered_reference_is_refused(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    figure_package = _populations(simulation).write_pfig(tmp_path / "populations.pfigf")
    manifest = _manifest(figure_package)
    manifest["datasetReferences"][0]["dataSha256"] = "0" * 64
    (figure_package / "manifest.json").write_text(json.dumps(manifest))
    from limelight.figure_package import FigurePackageError, read_figure_package

    with pytest.raises(FigurePackageError, match="dataSha256Prefix8"):
        read_figure_package(figure_package)


def test_the_same_figure_writes_the_same_bytes(tmp_path: Path) -> None:
    simulation = read_dataset_package(_package(tmp_path))
    first = _populations(simulation).write_pfig(tmp_path / "a" / "populations.pfig")
    second = _populations(simulation).write_pfig(tmp_path / "b" / "populations.pfig")
    with warnings.catch_warnings():
        assert first.read_bytes() == second.read_bytes()


def test_a_local_hdf_package_series_goes_through_a_figure_package(tmp_path: Path) -> None:
    h5 = tmp_path / "data" / "rec.h5"
    h5.parent.mkdir()
    with h5py.File(h5, "w") as handle:
        handle["/v"] = np.arange(N, dtype=float)
    source = hdf_dataset(id="recording", local_path=h5, y_arrays=[hdf_array("v", "/v")], index=Index.regular_int(0, 1))
    recording = read_dataset_package(write_dataset_package(source, tmp_path / "build" / "rec.lldsf.local"))
    fig, ax = mpl_capture.subplots()
    ax.series(recording.source, "v", label="Recording")
    fig.configure(id="rec", title="Recording")
    # Only a reference, so a plain folder will do: nothing local is named.
    folder = fig.write_pfig(tmp_path / "build" / "rec.pfigf")
    assert json.loads((folder / "manifest.json").read_text())["localFiles"] == []
    figure_package = fig.write_pfig(tmp_path / "build" / "rec.pfig")
    manifest = json.loads(__import__("zipfile").ZipFile(figure_package).read("manifest.json"))
    assert manifest["files"] == [] and manifest["localFiles"] == []
    assert manifest["datasetReferences"][0]["columns"] == ["v"]

    project = _report(recording.path)
    project.add_figure_package(figure_package)
    report = project.write(tmp_path / "out" / "report.llf.local")
    with open_limelight(report) as package:
        validate_manifest_semantics(package.manifest_json())
