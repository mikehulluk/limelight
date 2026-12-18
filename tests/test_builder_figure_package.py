"""A figure written with the builders, packaged as a figure package."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")

pytest.importorskip("PySide6")

from limelight import Figure
from limelight.figure_package import _used_dataset_ids, read_figure_package
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import (
    Index,
    LimelightProject,
    read_dataset,
    write_dataset,
    LineArtist,
    MapSpec,
    Panel,
    ScatterArtist,
    array,
    csv_dataset,
    figure_view_builder,
    map_action_add_dataset_scatter,
)

N = 30


def _waves(tmp_path: Path, *, scale: float = 1.0) -> Path:
    time = np.linspace(0.0, 10.0, N)
    source = csv_dataset(
        id="waves",
        arrays={
            "time": array(time.tolist(), dtype="double"),
            "y": array((np.sin(time) * scale).tolist(), dtype="double"),
            "unused": array(np.zeros(N).tolist(), dtype="double"),
        },
        index=Index.irregular_index_array(coordinate_array="time"),
    )
    folder = tmp_path if scale == 1.0 else tmp_path / "other"
    folder.mkdir(exist_ok=True)
    return write_dataset(source, folder / "waves.ssrec")


MARKS = csv_dataset(
    id="marks",
    arrays={"time": array([1.0, 5.0], dtype="double"), "y": array([0.5, -0.5], dtype="double")},
    index=Index.irregular_index_array(coordinate_array="time"),
)


def _figure(waves: Path, *extra: object) -> Figure:
    return Figure(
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
        datasets=[waves, MARKS, *extra],
    )


def _report(tmp_path: Path, waves: Path, figure: Path) -> LimelightProject:
    report = LimelightProject(title="report", authors=["tests"])
    report.add_dataset(read_dataset(waves))
    report.add_figure_package(figure)
    report.set_story_markdown("# Report\n\n@figure(waves-zoom)\n", base_dir=tmp_path)
    return report


def test_a_builder_figure_refers_to_the_dataset_it_read_and_carries_its_own_data(tmp_path: Path) -> None:
    waves = _waves(tmp_path)
    fig = _figure(waves)
    figure = fig.write_pfig(tmp_path / "waves.pfigf", views=[fig.view(id="waves-zoom").xlim(2.0, 4.0)])
    manifest = json.loads((figure / "manifest.json").read_text())
    # The panel's x is a column the figure uses, though no artist names it.
    assert [(item["datasetId"], item["columns"]) for item in manifest["datasetReferences"]] == [
        ("waves", ["time", "y"])
    ]
    assert [entry["path"] for entry in manifest["datasets"]] == ["datasets/marks.ssrec"]
    assert len(manifest["dataSha256"]) == 64
    assert (figure / "preview.png").read_bytes().startswith(b"\x89PNG")
    package = read_figure_package(figure)
    assert [view.id for view in package.views] == ["waves-zoom"]

    output = _report(tmp_path, waves, figure).write(tmp_path / "report.llf")
    with open_limelight(output) as package:
        manifest_json = package.manifest_json()
        validate_manifest_semantics(manifest_json, package.datasets(manifest_json))
    assert manifest_json["datasets"] == ["datasets/waves.ssrec", "datasets/marks.ssrec"]
    # A folder names every file where it is: the shared dataset's beside its
    # .ssrec, the figure's own in the figure package.
    assert sorted(path.name for path in (output / "datasets").iterdir()) == ["marks.ssrec", "waves.ssrec"]
    zipped = _report(tmp_path, waves, figure).write(tmp_path / "report.limelight")
    with open_limelight(zipped) as package:
        manifest_json = package.manifest_json()
        validate_manifest_semantics(manifest_json, package.datasets(manifest_json))
    with zipfile.ZipFile(zipped) as archive:
        assert sorted(name for name in archive.namelist() if name.startswith("datasets/")) == [
            "datasets/marks.csv", "datasets/marks.ssrec", "datasets/waves.csv", "datasets/waves.ssrec",
        ]


def test_the_same_figure_writes_the_same_bytes(tmp_path: Path) -> None:
    waves = _waves(tmp_path)
    first = _figure(waves).write_pfig(tmp_path / "a.pfig")
    second = _figure(waves).write_pfig(tmp_path / "b.pfig")
    assert first.read_bytes() == second.read_bytes()


def test_a_report_without_the_dataset_package_or_with_other_data_is_refused(tmp_path: Path) -> None:
    waves = _waves(tmp_path)
    figure = _figure(waves).write_pfig(tmp_path / "waves.pfigf")

    bare = LimelightProject(title="report", authors=["tests"])
    with pytest.raises(ValueError, match="add it first"):
        bare.add_figure_package(figure)

    stale = LimelightProject(title="report", authors=["tests"])
    stale.add_dataset(read_dataset(_waves(tmp_path, scale=2.0)))
    with pytest.raises(ValueError, match="stale"):
        stale.add_figure_package(figure)


def test_only_the_figures_own_views(tmp_path: Path) -> None:
    fig = _figure(_waves(tmp_path))
    with pytest.raises(ValueError, match="is of figure 'other'"):
        fig.write_pfig(tmp_path / "waves.pfigf", views=[figure_view_builder("other", id="other-view")])
    with pytest.raises(ValueError, match="needs an id"):
        fig.write_pfig(tmp_path / "waves.pfigf", views=[fig.view()])


def test_only_the_datasets_the_figure_draws_from_are_packed(tmp_path: Path) -> None:
    elsewhere = csv_dataset(id="elsewhere", arrays={"v": array([1.0], dtype="double")}, index=Index.no_index())
    figure = _figure(_waves(tmp_path), elsewhere).write_pfig(tmp_path / "waves.pfigf")
    manifest = json.loads((figure / "manifest.json").read_text())
    assert [entry["path"] for entry in manifest["datasets"]] == ["datasets/marks.ssrec"]


def test_a_map_names_its_dataset_in_an_action(tmp_path: Path) -> None:
    project = LimelightProject(title="map", authors=["tests"])
    project.add_dataset(csv_dataset(
        id="places",
        arrays={"lon": array([0.0], dtype="double"), "lat": array([51.0], dtype="double")},
        index=Index.no_index(),
    ))
    # Its name ends another's, which the map does not use.
    project.add_dataset(csv_dataset(id="aces", arrays={"v": array([1.0], dtype="double")}, index=Index.no_index()))
    spec = project.add_figure(Figure(
        id="places-map",
        title="Places",
        map_specs=[
            MapSpec(
                id="places-map-spec",
                actions=[map_action_add_dataset_scatter(id="points", data="places", longitude="lon", latitude="lat")],
            )
        ],
    ))
    assert _used_dataset_ids(spec, [*project.datasets]) == {"places"}


def test_a_figure_added_to_a_report_brings_its_datasets(tmp_path: Path) -> None:
    waves = _waves(tmp_path)
    report = LimelightProject(title="report", authors=["tests"])
    report.add_figure(_figure(waves))
    assert sorted(dataset.id for dataset in report.datasets) == ["marks", "waves"]
    assert report.datasets[0].path is not None  # read from its file, so referred to
    with pytest.raises(ValueError, match="already has a figure 'waves-figure'"):
        report.add_figure(_figure(waves))


def test_a_line_figure_takes_its_x_axis_from_the_datasets_index(tmp_path: Path) -> None:
    package = read_dataset(_waves(tmp_path))
    report = LimelightProject(title="report", authors=["tests"])
    spec = report.add_figure(Figure.line(id="line", title="Line", data=package, x="time", y=["y"]))
    assert spec.panels[0].x_axis.kind == "continuous" and spec.panels[0].data == "waves"
