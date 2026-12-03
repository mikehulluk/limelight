"""A figure written with the builders, packaged from a figure script's own project."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")

pytest.importorskip("PySide6")

from limelight.dataset_package import write_dataset_package
from limelight.figure_package import _used_dataset_ids, read_figure_package
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import (
    Index,
    LimelightProject,
    LineArtist,
    MapSpec,
    Panel,
    ScatterArtist,
    array,
    csv_source,
    figure_view_builder,
    map_action_add_dataset_scatter,
)

N = 30


def _waves(tmp_path: Path, *, scale: float = 1.0) -> Path:
    time = np.linspace(0.0, 10.0, N)
    source = csv_source(
        id="waves",
        arrays={
            "time": array(time.tolist(), dtype="double"),
            "y": array((np.sin(time) * scale).tolist(), dtype="double"),
            "unused": array(np.zeros(N).tolist(), dtype="double"),
        },
        index=Index.irregular_index_array(coordinate_array="time"),
    )
    return write_dataset_package(source, tmp_path / ("waves.lldsf" if scale == 1.0 else "waves-other.lldsf"))


def _figure_script(tmp_path: Path, waves: Path) -> LimelightProject:
    project = LimelightProject(title="figure script", authors=["tests"])
    project.add_dataset_package(waves)
    project.add_csv_dataset(
        id="marks",
        arrays={"time": array([1.0, 5.0], dtype="double"), "y": array([0.5, -0.5], dtype="double")},
        index=Index.irregular_index_array(coordinate_array="time"),
    )
    project.add_figure(
        id="waves-figure",
        title="Waves",
        panels=[
            Panel(
                lines=[LineArtist("y", label="Wave")],
                scatters=[ScatterArtist("y", data="marks", x="time", label="Marks")],
                data="waves",
                x="time",
            )
        ],
    )
    return project


def _report(tmp_path: Path, waves: Path, figure: Path) -> LimelightProject:
    report = LimelightProject(title="report", authors=["tests"])
    report.add_dataset_package(waves)
    report.add_figure_package(figure)
    report.set_story_markdown("# Report\n\n@figure(waves-zoom)\n", base_dir=tmp_path)
    return report


def test_a_builder_figure_refers_to_its_dataset_package_and_carries_its_own_data(tmp_path: Path) -> None:
    waves = _waves(tmp_path)
    figure = _figure_script(tmp_path, waves).write_figure_package(
        "waves-figure",
        tmp_path / "waves.pfigf",
        views=[figure_view_builder("waves-figure", id="waves-zoom").xlim(2.0, 4.0)],
    )
    manifest = json.loads((figure / "manifest.json").read_text())
    # The panel's x is a column the figure uses, though no artist names it.
    assert [(item["datasetId"], item["columns"]) for item in manifest["datasetReferences"]] == [
        ("waves", ["time", "y"])
    ]
    assert [entry["path"] for entry in manifest["files"]] == ["data/marks.csv"]
    assert (figure / "preview.png").read_bytes().startswith(b"\x89PNG")
    package = read_figure_package(figure)
    assert [view.id for view in package.views] == ["waves-zoom"]

    output = _report(tmp_path, waves, figure).write_folder(tmp_path / "report.llf")
    manifest_json = open_limelight(output).manifest_json()
    validate_manifest_semantics(manifest_json)
    assert sorted(path.name for path in (output / "data").iterdir()) == ["marks.csv", "waves.csv"]


def test_the_same_figure_writes_the_same_bytes(tmp_path: Path) -> None:
    waves = _waves(tmp_path)
    first = _figure_script(tmp_path, waves).write_figure_package("waves-figure", tmp_path / "a.pfig")
    second = _figure_script(tmp_path, waves).write_figure_package("waves-figure", tmp_path / "b.pfig")
    assert first.read_bytes() == second.read_bytes()


def test_a_report_without_the_dataset_package_or_with_other_data_is_refused(tmp_path: Path) -> None:
    waves = _waves(tmp_path)
    figure = _figure_script(tmp_path, waves).write_figure_package("waves-figure", tmp_path / "waves.pfigf")

    bare = LimelightProject(title="report", authors=["tests"])
    with pytest.raises(ValueError, match="add its dataset package first"):
        bare.add_figure_package(figure)

    stale = LimelightProject(title="report", authors=["tests"])
    stale.add_dataset_package(_waves(tmp_path, scale=2.0))
    with pytest.raises(ValueError, match="stale"):
        stale.add_figure_package(figure)


def test_only_a_figure_of_the_project_and_its_own_views(tmp_path: Path) -> None:
    project = _figure_script(tmp_path, _waves(tmp_path))
    with pytest.raises(ValueError, match="no figure 'missing'"):
        project.write_figure_package("missing", tmp_path / "missing.pfigf")
    with pytest.raises(ValueError, match="is of figure 'other'"):
        project.write_figure_package(
            "waves-figure", tmp_path / "waves.pfigf", views=[figure_view_builder("other", id="other-view")]
        )
    with pytest.raises(ValueError, match="needs an id"):
        project.write_figure_package("waves-figure", tmp_path / "waves.pfigf", views=[figure_view_builder("waves-figure")])


def test_only_the_datasets_the_figure_draws_from_are_packed(tmp_path: Path) -> None:
    project = _figure_script(tmp_path, _waves(tmp_path))
    project.add_csv_dataset(id="elsewhere", arrays={"v": array([1.0], dtype="double")}, index=Index.no_index())
    figure = project.write_figure_package("waves-figure", tmp_path / "waves.pfigf")
    manifest = json.loads((figure / "manifest.json").read_text())
    assert [entry["path"] for entry in manifest["files"]] == ["data/marks.csv"]


def test_a_map_names_its_dataset_in_an_action(tmp_path: Path) -> None:
    project = LimelightProject(title="map", authors=["tests"])
    project.add_csv_dataset(
        id="places",
        arrays={"lon": array([0.0], dtype="double"), "lat": array([51.0], dtype="double")},
        index=Index.no_index(),
    )
    # Its name ends another's, which the map does not use.
    project.add_csv_dataset(id="aces", arrays={"v": array([1.0], dtype="double")}, index=Index.no_index())
    spec = project.add_map_figure(
        id="places-map",
        title="Places",
        map_specs=[
            MapSpec(
                id="places-map-spec",
                actions=[map_action_add_dataset_scatter(id="points", data="places", longitude="lon", latitude="lat")],
            )
        ],
    )
    assert _used_dataset_ids(spec, [*project.datasets]) == {"places"}
