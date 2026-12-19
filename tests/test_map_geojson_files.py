"""A map's GeoJSON layer names a file on disk, which writing the report copies in."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from limelight import Figure, LimelightProject, map_action_add_geojson_layer, MapSpec
from limelight.reader import open_limelight

SHAPES = {"type": "FeatureCollection", "features": []}


def _project(*files: Path) -> LimelightProject:
    project = LimelightProject(title="t", authors=["tests"])
    project.add_figure(Figure(
        id="map",
        title="Map",
        map_specs=[
            MapSpec(
                id="m",
                actions=[map_action_add_geojson_layer(id=f"layer{index}", file=file) for index, file in enumerate(files)],
            )
        ],
    ))
    return project


def _geojson(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(SHAPES), encoding="utf-8")
    return path


@pytest.mark.parametrize("name", ["r.limelight", "r.llf"])
def test_the_layers_file_is_copied_into_the_report(tmp_path: Path, name: str) -> None:
    shapes = _geojson(tmp_path / "src" / "countries.geojson")
    with open_limelight(_project(shapes).write(tmp_path / name)) as package:
        assert json.loads(package.read_text("data/countries.geojson")) == SHAPES
        layer = package.manifest_json()["figures"][0]["mapSpecs"][0]["actions"][0]
        assert "data/countries.geojson" in json.dumps(layer)


def test_two_files_of_one_name_are_refused(tmp_path: Path) -> None:
    first = _geojson(tmp_path / "a" / "shapes.geojson")
    second = _geojson(tmp_path / "b" / "shapes.geojson")
    with pytest.raises(ValueError, match="two files would be written at 'data/shapes.geojson'"):
        _project(first, second).write(tmp_path / "r.llf")


def test_a_missing_file_is_refused_when_written(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no GeoJSON file"):
        _project(tmp_path / "nowhere.geojson").write(tmp_path / "r.llf")
    assert not (tmp_path / "r.llf").exists()


def test_a_figure_package_refuses_a_geojson_layer(tmp_path: Path) -> None:
    pytest.importorskip("PySide6")
    fig = Figure(
        id="map",
        title="Map",
        map_specs=[MapSpec(id="m", actions=[map_action_add_geojson_layer(id="l", file=_geojson(tmp_path / "s.geojson"))])],
    )
    from limelight import FigurePackageError

    with pytest.raises(FigurePackageError, match="cannot carry yet"):
        fig.write_pfig(tmp_path / "map.pfig")
