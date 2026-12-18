"""An hdf array can be one column of a 2-D (rows x columns) dataset, so a
file laid out that way is referenced as it stands rather than split into one
dataset per array. seriessource checks the binding against the file when the
dataset is made (`.checked()`), and `verify` reads it again."""

from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np
import pytest
import seriessource as ss

from limelight import Figure, hdf_dataset
from limelight.reader import LimelightError, open_limelight
from limelight.semantic import validate_manifest_semantics, verify_datasets
from limelight.writer import Index, LimelightProject, TimeSeriesArtist, hdf_array


def _wide_file(path: Path, rows: int = 10_000, cols: int = 3) -> Path:
    with h5py.File(path, "w") as f:
        values = np.arange(rows * cols, dtype=np.float64).reshape(rows, cols)
        f.create_dataset("/values", data=values, chunks=(1024, cols))
        f["/t"] = np.arange(rows, dtype=np.int64)
    return path


def _dataset(h5: Path, arrays):
    return hdf_dataset(id="rec", hdf5_path=h5, y_arrays=arrays, index=Index.regular_int(0, 1))


def test_a_column_of_a_2d_dataset_reads_as_that_column(tmp_path: Path) -> None:
    dataset = _dataset(_wide_file(tmp_path / "w.h5"), [hdf_array("b", "/values", column=1)])

    values = dataset["b"]
    assert len(values) == 10_000
    np.testing.assert_array_equal(values[:4], [1.0, 4.0, 7.0, 10.0])
    assert dataset.dtype("b") == "double"


def test_without_a_dtype_an_array_takes_the_datasets_type(tmp_path: Path) -> None:
    dataset = _dataset(_wide_file(tmp_path / "w.h5"), [hdf_array("v", "/values", column=0), hdf_array("t", "/t")])

    assert dataset.dtype("v") == "double"
    assert dataset.dtype("t") == "integer"


def test_the_binding_round_trips_through_the_package_and_verifies(tmp_path: Path) -> None:
    h5 = _wide_file(tmp_path / "w.h5")
    project = LimelightProject(title="wide", authors=["Test"])
    project.add_dataset(_dataset(h5, [hdf_array("a", "/values", column=0), hdf_array("c", "/values", column=2)]))
    project.add_figure(Figure.line(id="f", title="f", data="rec", x="", y=[], time_series=[TimeSeriesArtist(data="rec", array="c")]))
    project.write(tmp_path / "pkg")
    with open_limelight(tmp_path / "pkg") as package:
        manifest = package.manifest_json()
        datasets = package.datasets(manifest)
        validate_manifest_semantics(manifest, datasets)
        assert verify_datasets(datasets) == []
    [part] = datasets["rec"].tables[0].parts
    assert [(array.dataset, array.column) for array in part.arrays.values()] == [("/values", 0), ("/values", 2)]


def test_a_bad_binding_is_refused_where_it_is_made(tmp_path: Path) -> None:
    h5 = _wide_file(tmp_path / "w.h5")
    for arrays in (
        [hdf_array("x", "/values", column=3)],
        [hdf_array("x", "/values")],
        [hdf_array("x", "/t", column=0)],
    ):
        with pytest.raises(LimelightError, match="hdf dataset 'rec'"):
            _dataset(h5, arrays)
    with pytest.raises(LimelightError, match="no dataset /nope"):
        _dataset(h5, [hdf_array("x", "/nope")])


def test_a_changed_file_fails_verify(tmp_path: Path) -> None:
    h5 = _wide_file(tmp_path / "w.h5")
    spec = _dataset(h5, [hdf_array("a", "/values", column=0)]).spec
    with h5py.File(h5, "r+") as f:
        f["/values"][5, 0] = -1.0

    with pytest.raises(LimelightError, match="dataset 'rec'"):
        verify_datasets({"rec": spec})
    with pytest.raises(ss.SourceChangedError):
        spec.verify()
