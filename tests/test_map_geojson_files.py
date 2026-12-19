"""A map's GeoJSON layer names a file on disk, which the report and a figure package hold as `maps/<name>`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from limelight import Figure, LimelightProject, map_action_add_geojson_layer, MapSpec
from limelight.reader import open_limelight

SHAPES = {"type": "FeatureCollection", "features": []}


def _figure(*files: Path) -> Figure:
    return Figure(
        id="map",
        title="Map",
        map_specs=[MapSpec(actions=[map_action_add_geojson_layer(file=file) for file in files])],
    )


def _project(*files: Path) -> LimelightProject:
    project = LimelightProject(title="t", authors=["tests"])
    project.add_figure(_figure(*files))
    return project


def _geojson(path: Path, shapes: dict = SHAPES) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(shapes), encoding="utf-8")
    return path


@pytest.mark.parametrize("name", ["r.limelight", "r.llf"])
def test_the_layers_file_is_held_by_the_report(tmp_path: Path, name: str) -> None:
    shapes = _geojson(tmp_path / "src" / "countries.geojson")
    with open_limelight(_project(shapes).write(tmp_path / name)) as package:
        assert json.loads(package.read_text("maps/countries.geojson")) == SHAPES
        [figure] = package.figures().values()
        [layer] = figure.figure.map.layers
        assert layer.file == "maps/countries.geojson"


def test_two_different_files_of_one_name_are_refused(tmp_path: Path) -> None:
    first = _geojson(tmp_path / "a" / "shapes.geojson")
    second = _geojson(tmp_path / "b" / "shapes.geojson", {"type": "FeatureCollection", "features": [], "x": 1})
    with pytest.raises(ValueError, match="two different files would be written at 'maps/shapes.geojson'"):
        _project(first, second).write(tmp_path / "r.llf")


def test_a_missing_file_is_refused_when_the_layer_is_made(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        map_action_add_geojson_layer(file=tmp_path / "nowhere.geojson")


def test_a_layer_file_is_a_geojson_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="is a .geojson file"):
        map_action_add_geojson_layer(file=tmp_path / "shapes.json")


def test_a_figure_package_carries_its_geojson_layer_into_a_report(tmp_path: Path) -> None:
    package = _figure(_geojson(tmp_path / "src" / "s.geojson")).write_pfig(tmp_path / "map.pfig")
    project = LimelightProject(title="t", authors=["tests"])
    project.add_figure_package(package)
    with open_limelight(project.write(tmp_path / "r.llf")) as written:
        assert json.loads(written.read_text("maps/s.geojson")) == SHAPES
        written.checked()
        [figure] = written.figures().values()
        [layer] = figure.figure.map.layers
        assert layer.file == "maps/s.geojson"
