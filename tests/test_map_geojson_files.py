"""A map's GeoJSON layer names a file on disk, which the report and a figure package hold as `maps/<name>`."""

from __future__ import annotations

import json
from pathlib import Path

import pfig
import pytest

from limelight import Figure, LimelightProject
from limelight.reader import open_limelight

SHAPES = {"type": "FeatureCollection", "features": []}


def _figure(*files: Path) -> Figure:
    return Figure(id="map", title="Map", map=pfig.Map(layers=[pfig.GeoJsonLayer(file=file) for file in files]))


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
    with pytest.raises(ValueError, match="two different layers' files are both called 'shapes.geojson'"):
        _project(first, second)


def test_a_missing_file_is_refused_when_the_figure_is_added(tmp_path: Path) -> None:
    figure = _figure(tmp_path / "nowhere.geojson")
    with pytest.raises(FileNotFoundError):
        LimelightProject(title="t", authors=["tests"]).add_figure(figure)


def test_a_layer_file_is_a_geojson_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="is a .geojson file"):
        _figure(tmp_path / "shapes.json")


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


# --- drawing a layer ------------------------------------------------------------

SQUARE = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": {
    "type": "Polygon", "coordinates": [[[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0], [0.0, 0.0]]]}}]}


def _drawn_map(tmp_path: Path, **layer):
    import warnings

    from limelight.app import LimelightRuntime
    from limelight.figure_render import static_figure_view

    shapes = _geojson(tmp_path / "src" / "square.geojson", SQUARE)
    project = LimelightProject(title="t", authors=["tests"])
    project.add_figure(Figure(id='map', title='Map', map=pfig.Map(layers=[pfig.GeoJsonLayer(file=shapes, **layer)])))
    with open_limelight(project.write(tmp_path / "r.llf")) as package:
        manifest, _ = package.checked()
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            return static_figure_view(LimelightRuntime(package, manifest), "map", figure_view_index=None,
                                      figure_view_actions=(), parameter_values={}, width=600, height=400,
                                      layout_dpi=96)


def test_a_labelled_layer_is_in_the_legend_in_its_colours(tmp_path: Path) -> None:
    from matplotlib.colors import to_hex

    figure = _drawn_map(tmp_path, label="Land", fill="#336699", stroke="#112233")
    legend = figure.axes[0].get_legend()
    assert [text.get_text() for text in legend.get_texts()] == ["Land"]
    [handle] = legend.legend_handles
    assert (to_hex(handle.get_facecolor()), to_hex(handle.get_edgecolor())) == ("#336699", "#112233")


def test_an_unlabelled_layer_is_not(tmp_path: Path) -> None:
    assert _drawn_map(tmp_path).axes[0].get_legend() is None


def test_a_layer_holds_only_the_colours_its_author_set(tmp_path: Path) -> None:
    shapes = _geojson(tmp_path / "src" / "square.geojson", SQUARE)
    figure = LimelightProject(title="t", authors=["tests"]).add_figure(
        Figure(id="map", title="Map", map=pfig.Map(layers=[pfig.GeoJsonLayer(file=shapes, label="Land")])))
    [layer] = figure.map.layers
    assert (layer.fill, layer.stroke, layer.alpha) == (None, None, None)
