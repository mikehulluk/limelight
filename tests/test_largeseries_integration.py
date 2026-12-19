"""timeSeries artists draw a column of any length through lightspeed, from
any dataset (CSV or HDF5) whose table has an index; line, scatter and stem
artists read at most MAX_ARTIST_ROWS rows; one artist's columns come from one
table of one dataset."""

from __future__ import annotations

import dataclasses

from pathlib import Path

import h5py
import numpy as np
import pfig
import pytest
import seriessource as ss

from limelight import csv_dataset, Figure, hdf_dataset, semantic
from limelight.datasets import MAX_ARTIST_ROWS
from limelight.reader import LimelightError, LimelightPackage
from limelight.writer import AxisDataType, LimelightProject, TimeSeriesArtist, hdf_array


def _hdf_package(tmp_path: Path, rows: int = 1000, **artist_fields: object) -> Path:
    h5_path = tmp_path / "series.h5"
    with h5py.File(h5_path, "w") as handle:
        handle.create_dataset("/y", data=np.arange(rows, dtype=np.float64))

    project = LimelightProject(title="HDF Test", authors=["Test"])
    project.add_dataset(hdf_dataset(
        id="bigseries",
        hdf5_path=h5_path,
        y_arrays=[hdf_array("value", "/y")],
        step="1 ms", start="0 ms",
    ))
    project.add_figure(Figure.line(
        id="fig1",
        title="Big Series",
        data="bigseries",
        x="unused",
        artists=[TimeSeriesArtist(data="bigseries", array="value", **artist_fields)],
    ))

    out_dir = tmp_path / "pkg.llf"
    project.write(out_dir)
    return out_dir


def _opened(package_dir: Path) -> tuple[dict, dict, dict]:
    with LimelightPackage.open(package_dir) as package:
        manifest = package.manifest_json()
        return manifest, package.datasets(), package.figures()


def test_an_hdf_dataset_is_an_ssrec_naming_its_file_where_it_is(tmp_path: Path) -> None:
    package_dir = _hdf_package(tmp_path)
    manifest, datasets, figures = _opened(package_dir)

    assert manifest["datasets"] == ["datasets/bigseries.ssrec"]
    spec = datasets["bigseries"]
    [table] = spec.tables
    [part] = table.parts
    [(_, _, array)] = part.all_arrays()
    assert isinstance(array, ss.Hdf5) and array.dataset == "/y"
    # A folder package names the script's own file in place; nothing is copied.
    assert Path(array.file.path).resolve() == (tmp_path / "series.h5").resolve()

    [artist] = figures["fig1"].figure.panels[0].artists
    assert (artist.data, artist.y) == ("bigseries", "value")


def test_timeseries_artist_colours_round_trip_and_validate(tmp_path: Path) -> None:
    manifest, datasets, figures = _opened(_hdf_package(tmp_path, color="#123456", fill_color="orange", fill_alpha=0.4))

    [artist] = next(iter(figures.values())).figure.panels[0].artists
    assert artist.color == "#123456"
    assert artist.fill_color == "orange"
    assert artist.fill_alpha == 0.4
    semantic.validate_manifest_semantics(manifest, datasets, figures)


@pytest.mark.parametrize(
    ("artist_fields", "message"),
    [
        ({"fill_color": "not-a-colour"}, "fillColor: 'not-a-colour' must be a colour"),
        ({"fill_alpha": 1.5}, "fillAlpha: 1.5 must be within 0..1"),
    ],
)
def test_timeseries_artist_bad_fill_is_refused_by_the_writer(tmp_path: Path, artist_fields: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _hdf_package(tmp_path, **artist_fields)


def _line_on(figures: dict, datasets: dict, data: str, x: str, y: str) -> None:
    """The one figure's first panel made a number line of one line artist, `data`'s `y` over its `x`."""
    [(figure_id, package)] = figures.items()
    panel = dataclasses.replace(package.figure.panels[0], x=pfig.ContinuousAxis(),
                                artists=[pfig.Line(data=data, x=x, y=y)])
    figure = dataclasses.replace(package.figure, panels=[panel, *package.figure.panels[1:]])
    figures[figure_id] = dataclasses.replace(package, figure=figure,
                                             datasets=[pfig.ReferencedDataset.of(datasets[data])])


def test_a_line_artist_may_draw_an_hdf_dataset_of_up_to_a_million_rows(tmp_path: Path) -> None:
    manifest, datasets, figures = _opened(_hdf_package(tmp_path, rows=MAX_ARTIST_ROWS))
    _line_on(figures, datasets, "bigseries", "value", "value")

    semantic.validate_manifest_semantics(manifest, datasets, figures)


def test_a_line_artist_over_a_million_rows_is_rejected(tmp_path: Path) -> None:
    manifest, datasets, figures = _opened(_hdf_package(tmp_path, rows=MAX_ARTIST_ROWS + 1))
    _line_on(figures, datasets, "bigseries", "value", "value")

    with pytest.raises(LimelightError, match="reads at most 1,000,000; draw it with a timeSeries artist"):
        semantic.validate_manifest_semantics(manifest, datasets, figures)


def test_one_artist_cannot_pair_columns_of_two_datasets(tmp_path: Path) -> None:
    project = LimelightProject(title="Pairs", authors=["Test"])
    project.add_dataset(csv_dataset(id="a", arrays={"x": [1.0, 2.0]}))
    project.add_dataset(csv_dataset(id="b", arrays={"y": [3.0, 4.0]}))
    project.add_figure(Figure.line(id="fig", title="Fig", data="a", x="x", artists=[]))
    project.write(tmp_path / "pkg.llf")
    manifest, datasets, figures = _opened(tmp_path / "pkg.llf")
    # An artist draws one dataset (`data`): a column of another is not one of its.
    _line_on(figures, datasets, "a", "x", "y")

    with pytest.raises(LimelightError, match="dataset 'a' has no column 'y'"):
        semantic.validate_manifest_semantics(manifest, datasets, figures)


def _csv_timeseries_package(tmp_path: Path, x) -> Path:
    project = LimelightProject(title="CSV Test", authors=["Test"])
    project.add_dataset(csv_dataset(id="csvsrc", arrays={"y": [2.0, 4.0, 3.0]}, x=x))
    project.add_figure(Figure.line(
        id="fig2", title="CSV Fig", data="csvsrc", x="unused", artists=[TimeSeriesArtist(data="csvsrc", array="y")],
        x_axis=AxisDataType.time_series(label="Day", calendar="CalendarDay"),
    ))
    project.write(tmp_path / "pkg.llf")
    return tmp_path / "pkg.llf"


def test_a_timeseries_artist_may_draw_a_csv_dataset(tmp_path: Path) -> None:
    manifest, datasets, figures = _opened(_csv_timeseries_package(tmp_path, ss.Range("2026-08-01T00:00:00Z", "1 h")))

    semantic.validate_manifest_semantics(manifest, datasets, figures)


def test_a_timeseries_artist_may_draw_a_range_of_months(tmp_path: Path) -> None:
    manifest, datasets, figures = _opened(_csv_timeseries_package(tmp_path, ss.Range("2024-01", "1 month")))

    semantic.validate_manifest_semantics(manifest, datasets, figures)


