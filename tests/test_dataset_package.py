"""Dataset packages: one dataset, written once, read by figures and added to a report."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import h5py
import numpy as np
import pytest

from limelight import cli
from limelight.dataset_package import (
    DatasetPackageError,
    column_of,
    read_dataset_package,
    write_dataset_package,
)
from limelight.local_files import LocalFileError
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import (
    Index,
    LimelightProject,
    SourceProvenance,
    array,
    csv_dataset,
    hdf_array,
    hdf_dataset,
)

TIMES = [0.0, 0.05, 0.1, 1.0 / 3.0, 1234567.000001]
PREY = [10.0, 10.123456789012345, 0.1, 2.0**-30, 1e-300]


def _simulation(*, title: str = "Population simulation", prey: list[float] = PREY) -> object:
    return csv_dataset(
        id="population-simulation",
        title=title,
        arrays={
            "time": array(TIMES, dtype="double", label="Time", unit="cycles"),
            "prey": array(prey, dtype="double", label="Prey"),
            "count": array([1, 2, 3, 4, 5], dtype="natural"),
            "delta": array([-1, 0, 1, None, 2], dtype="integer"),
            "alive": array([True, False, True, True, False], dtype="boolean"),
            "region": array(["North", "South", "East", "West", "North"], dtype="category"),
            "note": array(["a", None, "c,d", 'say "hi"', "e"], dtype="text"),
            "gap": array([1.5, None, 2.5, None, 3.5], dtype="double"),
        },
        index=Index.irregular_index_array(coordinate_array="time", unit="cycles"),
        provenance=SourceProvenance(origin="Synthetic"),
    )


def _h5(path: Path, *, offset: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as handle:
        handle["/v"] = np.arange(50, dtype=np.float64) + offset
        handle["/m"] = np.arange(100, dtype=np.float64).reshape(50, 2)
    return path


def _hdf(**kwargs: object) -> object:
    return hdf_dataset(
        id="recording",
        y_arrays=[hdf_array("v", "/v"), hdf_array("second", "/m", column=1)],
        index=Index.regular_int(0, 1),
        **kwargs,
    )


def _manifest(package: Path) -> dict:
    return json.loads((package / "manifest.json").read_text())


def _written_manifest(project: LimelightProject, path: Path) -> dict:
    with open_limelight(project.write(path)) as package:
        manifest = package.manifest_json()
    validate_manifest_semantics(manifest)
    return manifest


# --- csv_dataset -------------------------------------------------------------


def test_csv_source_is_a_dataset_no_project_holds_yet() -> None:
    source = _simulation()
    project = LimelightProject(title="t", authors=["a"])
    assert project.datasets == ()
    assert project.add_dataset(source) is source
    assert project.add_dataset(source) is source
    assert project.datasets == (source,)


def test_a_second_dataset_under_a_taken_id_is_refused() -> None:
    project = LimelightProject(title="t", authors=["a"])
    project.add_dataset(_simulation())
    with pytest.raises(ValueError, match="already has a dataset 'population-simulation'"):
        project.add_dataset(_simulation())
    with pytest.raises(ValueError, match="already has a dataset"):
        project.add_dataset(csv_dataset(id="population-simulation", arrays={"x": [1.0]}))


# --- writing and reading ----------------------------------------------------


@pytest.mark.parametrize("name", ["sim.lldsf", "sim.llds"])
def test_every_column_reads_back_as_it_was_written(tmp_path: Path, name: str) -> None:
    package = read_dataset_package(write_dataset_package(_simulation(), tmp_path / name))
    assert package.id == "population-simulation"
    assert package.columns() == ["time", "prey", "count", "delta", "alive", "region", "note", "gap"]
    assert package["time"].tolist() == TIMES
    assert package["prey"].tolist() == PREY
    assert package["count"].dtype == np.int64 and package["count"].tolist() == [1, 2, 3, 4, 5]
    assert np.isnan(package["delta"][3]) and package["delta"][[0, 1, 2, 4]].tolist() == [-1, 0, 1, 2]
    assert package["alive"].dtype == bool and package["alive"].tolist() == [True, False, True, True, False]
    assert package["region"].tolist() == ["North", "South", "East", "West", "North"]
    assert package["note"].tolist() == ["a", None, "c,d", 'say "hi"', "e"]
    assert np.isnan(package["gap"][1]) and package["gap"][2] == 2.5


def test_a_column_is_the_same_read_only_array_every_time(tmp_path: Path) -> None:
    package = read_dataset_package(write_dataset_package(_simulation(), tmp_path / "sim.lldsf"))
    prey = package["prey"]
    assert package["prey"] is prey
    assert column_of(prey) == (package, "prey")
    assert column_of(prey.copy()) is None
    assert column_of(prey[1:]) is None
    with pytest.raises(ValueError):
        prey[0] = 1.0
    with pytest.raises(KeyError, match="has no column 'wolves'"):
        package["wolves"]


def test_dates_come_back_as_dates(tmp_path: Path) -> None:
    source = csv_dataset(id="days", arrays={"day": array(["2024-01-01", "2024-02-29"], dtype="date"), "v": [1.0, 2.0]})
    package = read_dataset_package(write_dataset_package(source, tmp_path / "days.lldsf"))
    assert package["day"].dtype == np.dtype("datetime64[D]")
    assert package["day"].tolist()[1].isoformat() == "2024-02-29"


@pytest.mark.parametrize("name", ["sim.lldsf", "sim.llds"])
def test_the_same_dataset_writes_the_same_bytes(tmp_path: Path, name: str) -> None:
    first = write_dataset_package(_simulation(), tmp_path / "a" / name)
    second = write_dataset_package(_simulation(), tmp_path / "b" / name)
    if first.is_dir():
        assert {p.name: p.read_bytes() for p in first.rglob("*") if p.is_file()} == {
            p.name: p.read_bytes() for p in second.rglob("*") if p.is_file()
        }
    else:
        assert first.read_bytes() == second.read_bytes()


def test_a_new_title_is_a_new_package_but_the_same_data(tmp_path: Path) -> None:
    base = read_dataset_package(write_dataset_package(_simulation(), tmp_path / "a.lldsf"))
    retitled = read_dataset_package(write_dataset_package(_simulation(title="Renamed"), tmp_path / "b.lldsf"))
    changed = read_dataset_package(write_dataset_package(_simulation(prey=[*PREY[:-1], 7.0]), tmp_path / "c.lldsf"))
    assert retitled.content_sha256 != base.content_sha256
    assert retitled.data_sha256 == base.data_sha256
    assert changed.data_sha256 != base.data_sha256
    assert len(base.content_sha256) == len(base.data_sha256) == 64


def test_a_dataset_package_is_named_for_what_it_is(tmp_path: Path) -> None:
    with pytest.raises(DatasetPackageError, match="a dataset package is named"):
        write_dataset_package(_simulation(), tmp_path / "sim.csv")
    with pytest.raises(DatasetPackageError, match="has none"):
        write_dataset_package(_simulation(), tmp_path / "sim.lldsf.local")
    write_dataset_package(_simulation(), tmp_path / "sim.lldsf")
    with pytest.raises(FileExistsError):
        write_dataset_package(_simulation(), tmp_path / "sim.lldsf")
    write_dataset_package(_simulation(), tmp_path / "sim.lldsf", overwrite=True)


# --- HDF5 -------------------------------------------------------------------


@pytest.mark.parametrize("name", ["rec.lldsf", "rec.llds"])
def test_a_bundled_hdf_dataset_holds_its_file(tmp_path: Path, name: str) -> None:
    package = read_dataset_package(write_dataset_package(_hdf(hdf5_path=_h5(tmp_path / "rec.h5")), tmp_path / name))
    assert package.columns() == ["v", "second"]
    assert package["v"].tolist() == list(np.arange(50, dtype=float))
    assert package["second"].tolist() == list(np.arange(1, 100, 2, dtype=float))
    assert package.source.hdf5_source_path is not None


def test_a_local_hdf_dataset_names_its_file_and_bundles(tmp_path: Path) -> None:
    os.chdir(tmp_path)
    _h5(tmp_path / "data" / "rec.h5")
    local = write_dataset_package(_hdf(local_path="data/rec.h5"), tmp_path / "out" / "rec.lldsf.local")
    entry = _manifest(local)["localFiles"][0]
    assert entry["path"] == "../data/rec.h5"
    assert _manifest(local)["files"] == []
    read = read_dataset_package(local)
    assert read["v"][3] == 3.0

    with pytest.raises(DatasetPackageError, match="references a local file"):
        write_dataset_package(_hdf(local_path="data/rec.h5"), tmp_path / "rec.lldsf")
    assert cli.main(["bundle", str(local)]) == 0
    bundled = read_dataset_package(tmp_path / "out" / "rec.lldsf")
    assert bundled.data_sha256 == read.data_sha256
    assert [item["path"] for item in _manifest(tmp_path / "out" / "rec.lldsf")["files"]] == [bundled.dataset.path]
    assert bundled["v"].tolist() == read["v"].tolist()


def test_a_plain_dataset_folder_bundles_to_a_zip(tmp_path: Path) -> None:
    folder = write_dataset_package(_hdf(hdf5_path=_h5(tmp_path / "rec.h5")), tmp_path / "rec.lldsf")
    assert cli.main(["bundle", str(folder)]) == 0
    zipped = read_dataset_package(tmp_path / "rec.llds")
    assert zipped.data_sha256 == read_dataset_package(folder).data_sha256
    assert zipped["v"].tolist() == list(np.arange(50, dtype=float))


def test_a_local_file_that_changed_is_refused(tmp_path: Path) -> None:
    h5 = _h5(tmp_path / "rec.h5")
    local = write_dataset_package(_hdf(local_path=h5), tmp_path / "rec.lldsf.local")
    _h5(h5, offset=1.0)
    with pytest.raises(LocalFileError):
        read_dataset_package(local)


def test_a_local_reference_outside_a_local_folder_is_corrupt(tmp_path: Path) -> None:
    local = write_dataset_package(_hdf(local_path=_h5(tmp_path / "rec.h5")), tmp_path / "rec.lldsf.local")
    renamed = tmp_path / "rec.lldsf"
    shutil.copytree(local, renamed)
    with pytest.raises(DatasetPackageError, match="corrupt"):
        read_dataset_package(renamed)


# --- tampering --------------------------------------------------------------


def test_changed_data_is_refused(tmp_path: Path) -> None:
    package = write_dataset_package(_simulation(), tmp_path / "sim.lldsf")
    csv_path = package / "data" / "population-simulation.csv"
    csv_path.write_bytes(csv_path.read_bytes().replace(b"10.0", b"11.0"))
    with pytest.raises(DatasetPackageError, match="not the file the manifest gives"):
        read_dataset_package(package)


def test_a_changed_spec_or_digest_is_refused(tmp_path: Path) -> None:
    package = write_dataset_package(_simulation(), tmp_path / "sim.lldsf")
    spec_path = package / "spec.json"
    original = spec_path.read_text()
    spec_path.write_text(original.replace("Population simulation", "Something else"))
    with pytest.raises(DatasetPackageError, match="contentSha256"):
        read_dataset_package(package)
    spec_path.write_text(original)

    manifest = _manifest(package)
    manifest["dataSha256"] = "0" * 64
    (package / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(DatasetPackageError, match="dataSha256"):
        read_dataset_package(package)


def test_a_spec_that_imports_dhall_is_refused(tmp_path: Path) -> None:
    source = _hdf(hdf5_path=_h5(tmp_path / "rec.h5"))
    source.index = Index(expr="./evil.dhall")
    with pytest.raises(DatasetPackageError, match="import"):
        read_dataset_package(write_dataset_package(source, tmp_path / "rec.lldsf"))


# --- into a project ---------------------------------------------------------


@pytest.mark.parametrize("name", ["sim.lldsf", "sim.llds"])
def test_a_dataset_package_goes_into_a_project(tmp_path: Path, name: str) -> None:
    package = write_dataset_package(_simulation(), tmp_path / name)
    project = LimelightProject(title="report", authors=["Test"])
    added = project.add_dataset_package(package)
    assert project.add_dataset_package(package) is added
    assert project.datasets == (added,)
    assert added.csv_bytes() == _simulation().csv_bytes()

    manifest = _written_manifest(project, tmp_path / "report.llf")
    (source,) = manifest["sources"]
    assert source["id"] == "population-simulation"
    assert (tmp_path / "report.llf" / source["path"]).read_bytes() == _simulation().csv_bytes()


def test_another_dataset_under_the_same_id_is_refused(tmp_path: Path) -> None:
    first = write_dataset_package(_simulation(), tmp_path / "a.lldsf")
    other = write_dataset_package(_simulation(title="Other"), tmp_path / "b.lldsf")
    project = LimelightProject(title="report", authors=["Test"])
    project.add_dataset_package(first)
    with pytest.raises(ValueError, match="from another dataset package"):
        project.add_dataset_package(other)

    declared = LimelightProject(title="report", authors=["Test"])
    declared.add_dataset(_simulation())
    with pytest.raises(ValueError, match="declared by the project itself"):
        declared.add_dataset_package(first)


def test_a_local_dataset_package_stays_local_in_the_project(tmp_path: Path) -> None:
    os.chdir(tmp_path)
    _h5(tmp_path / "data" / "rec.h5")
    package = write_dataset_package(_hdf(local_path="data/rec.h5"), tmp_path / "build" / "rec.lldsf.local")
    project = LimelightProject(title="report", authors=["Test"])
    project.add_dataset_package(package)
    report = project.write(tmp_path / "out" / "report.llf.local")
    text = (report / "project.dhall").read_text()
    assert "../data/rec.h5" in text
    with pytest.raises(ValueError, match="local"):
        project.write(tmp_path / "out" / "report.llf")
