"""timeSeries artists draw a column of any length through lightspeed, from
any dataset (CSV or HDF5) whose table has an index; line, scatter and stem
artists read at most MAX_ARTIST_ROWS rows; one artist's columns come from one
table of one dataset."""

from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np
import pytest
import seriessource as ss

from limelight import csv_dataset, Figure, hdf_dataset, semantic
from limelight.datasets import MAX_ARTIST_ROWS
from limelight.reader import LimelightError, LimelightPackage
from limelight.writer import AxisDataType, Index, LimelightProject, TimeSeriesArtist, hdf_array


def _hdf_package(tmp_path: Path, rows: int = 1000, index=None, **artist_fields: object) -> Path:
    h5_path = tmp_path / "series.h5"
    with h5py.File(h5_path, "w") as handle:
        handle.create_dataset("/y", data=np.arange(rows, dtype=np.float64))

    project = LimelightProject(title="HDF Test", authors=["Test"])
    project.add_dataset(hdf_dataset(
        id="bigseries",
        hdf5_path=h5_path,
        y_arrays=[hdf_array("value", "/y")],
        index=index or Index.regular_time("1 ms"),
    ))
    project.add_figure(Figure.line(
        id="fig1",
        title="Big Series",
        data="bigseries",
        x="unused",
        y=[],
        time_series=[TimeSeriesArtist(data="bigseries", array="value", **artist_fields)],
    ))

    out_dir = tmp_path / "pkg"
    project.write(out_dir)
    return out_dir


def _opened(package_dir: Path) -> tuple[dict, dict]:
    with LimelightPackage.open(package_dir) as package:
        manifest = package.manifest_json()
        return manifest, package.datasets(manifest)


def test_an_hdf_dataset_is_an_ssrec_naming_its_file_where_it_is(tmp_path: Path) -> None:
    package_dir = _hdf_package(tmp_path)
    manifest, datasets = _opened(package_dir)

    assert manifest["datasets"] == ["datasets/bigseries.ssrec"]
    spec = datasets["bigseries"]
    [table] = spec.tables
    [part] = table.parts
    [(_, _, array)] = part.all_arrays()
    assert isinstance(array, ss.Hdf5) and array.dataset == "/y"
    # A folder package names the script's own file in place; nothing is copied.
    assert Path(array.file.path).resolve() == (tmp_path / "series.h5").resolve()

    [artist] = manifest["figures"][0]["axesSpecs"][0]["actions"]
    assert artist["y"] == "bigseries['value']"
    assert artist["transform"] == "identity"


def test_timeseries_artist_colours_round_trip_and_validate(tmp_path: Path) -> None:
    manifest, datasets = _opened(_hdf_package(tmp_path, color="#123456", fill_color="tab:orange", fill_alpha=0.4))

    [artist] = manifest["figures"][0]["axesSpecs"][0]["actions"]
    assert artist["color"] == "#123456"
    assert artist["fillColor"] == "tab:orange"
    assert artist["fillAlpha"] == 0.4
    semantic.validate_manifest_semantics(manifest, datasets)


@pytest.mark.parametrize(
    ("artist_fields", "message"),
    [
        ({"fill_color": "not-a-colour"}, "invalid fillColor"),
        ({"fill_alpha": 1.5}, "fillAlpha 1.5 is outside 0..1"),
    ],
)
def test_timeseries_artist_bad_fill_is_rejected(tmp_path: Path, artist_fields: dict, message: str) -> None:
    manifest, datasets = _opened(_hdf_package(tmp_path, **artist_fields))

    with pytest.raises(LimelightError, match=message):
        semantic.validate_manifest_semantics(manifest, datasets)


def _line_on(manifest: dict, x: str, y: str) -> None:
    manifest["figures"][0]["axesSpecs"][0]["xAxis"]["dataType"] = {"unit": "", "scale": "Linear"}
    manifest["figures"][0]["axesSpecs"][0]["actions"] = [
        {"id": "line", "x": x, "y": y, "label": None, "visibleWhen": None}
    ]


def test_a_line_artist_may_draw_an_hdf_dataset_of_up_to_a_million_rows(tmp_path: Path) -> None:
    manifest, datasets = _opened(_hdf_package(tmp_path, rows=MAX_ARTIST_ROWS))
    _line_on(manifest, "bigseries['value']", "bigseries['value']")

    semantic.validate_manifest_semantics(manifest, datasets)


def test_a_line_artist_over_a_million_rows_is_rejected(tmp_path: Path) -> None:
    manifest, datasets = _opened(_hdf_package(tmp_path, rows=MAX_ARTIST_ROWS + 1))
    _line_on(manifest, "bigseries['value']", "bigseries['value']")

    with pytest.raises(LimelightError, match="reads at most 1,000,000; draw it with a timeSeries artist"):
        semantic.validate_manifest_semantics(manifest, datasets)


def test_one_artist_cannot_pair_columns_of_two_datasets(tmp_path: Path) -> None:
    project = LimelightProject(title="Pairs", authors=["Test"])
    project.add_dataset(csv_dataset(id="a", arrays={"x": [1.0, 2.0]}))
    project.add_dataset(csv_dataset(id="b", arrays={"y": [3.0, 4.0]}))
    project.add_figure(Figure.line(id="fig", title="Fig", data="a", x="x", y=[]))
    project.write(tmp_path / "pkg")
    manifest, datasets = _opened(tmp_path / "pkg")
    _line_on(manifest, "a['x']", "b['y']")

    with pytest.raises(LimelightError, match="pairs columns of datasets 'b' and 'a'"):
        semantic.validate_manifest_semantics(manifest, datasets)


def _csv_timeseries_package(tmp_path: Path, index) -> Path:
    project = LimelightProject(title="CSV Test", authors=["Test"])
    project.add_dataset(csv_dataset(id="csvsrc", arrays={"y": [2.0, 4.0, 3.0]}, index=index))
    project.add_figure(Figure.line(
        id="fig2", title="CSV Fig", data="csvsrc", x="unused", y=[],
        x_axis=AxisDataType.time_series(label="Day", calendar="CalendarDay"),
        time_series=[TimeSeriesArtist(data="csvsrc", array="y")],
    ))
    project.write(tmp_path / "pkg")
    return tmp_path / "pkg"


def test_a_timeseries_artist_may_draw_a_csv_dataset(tmp_path: Path) -> None:
    manifest, datasets = _opened(_csv_timeseries_package(tmp_path, Index.regular_time("1 h", start="2026-08-01T00:00:00Z")))

    semantic.validate_manifest_semantics(manifest, datasets)


def test_a_timeseries_artist_may_draw_a_calendar_index(tmp_path: Path) -> None:
    manifest, datasets = _opened(_csv_timeseries_package(tmp_path, Index.regular_calendar("2024-01", render_anchor="periodStart")))

    semantic.validate_manifest_semantics(manifest, datasets)


def test_a_timeseries_artist_with_a_transform_is_rejected(tmp_path: Path) -> None:
    manifest, datasets = _opened(_hdf_package(tmp_path))
    [artist] = manifest["figures"][0]["axesSpecs"][0]["actions"]
    artist["transform"] = "log10"

    with pytest.raises(LimelightError, match="only identity is supported"):
        semantic.validate_manifest_semantics(manifest, datasets)
