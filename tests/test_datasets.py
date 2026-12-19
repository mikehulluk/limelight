"""Datasets: seriessource recordings, made with the writer API
(`csv_dataset`, `hdf_dataset`), saved as an `.ssrec` beside their files
(`write_dataset`) for other build steps to read (`read_dataset`), and added
to a project as `datasets/<id>.ssrec`."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import h5py
import numpy as np
import pytest
import seriessource as ss

from limelight import cli
from limelight.datasets import column_of
from limelight.reader import LimelightError, open_limelight
from limelight.semantic import validate_manifest_semantics, verify_datasets
from limelight.writer import (
    LimelightProject,
    SourceProvenance,
    array,
    csv_dataset,
    hdf_array,
    hdf_dataset,
    read_dataset,
    write_dataset,
)

TIMES = [0.0, 0.05, 0.1, 1.0 / 3.0, 1234567.000001]
PREY = [10.0, 10.123456789012345, 0.1, 2.0**-30, 1e-300]


def _simulation(*, title: str = "Population simulation", prey: list[float] = PREY):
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
        x="time",
        provenance=SourceProvenance(origin="Synthetic"),
    )


def _h5(path: Path, *, offset: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as handle:
        handle["/v"] = np.arange(50, dtype=np.float64) + offset
        handle["/m"] = np.arange(100, dtype=np.float64).reshape(50, 2)
    return path


def _hdf(path: Path):
    return hdf_dataset(
        id="recording",
        hdf5_path=path,
        y_arrays=[hdf_array("v", "/v"), hdf_array("second", "/m", column=1)],
    )


def _written_manifest(project: LimelightProject, path: Path) -> tuple[dict, dict]:
    with open_limelight(project.write(path)) as package:
        manifest = package.manifest_json()
        datasets = package.datasets()
        figures = package.figures()
        validate_manifest_semantics(manifest, datasets, figures)
        assert verify_datasets(datasets) == []
    return manifest, datasets


def _saved_files(path: Path) -> list[str]:
    """The paths of the files an .ssrec names, as it is saved."""
    found: list[str] = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            if value.get("kind") == "path" and isinstance(value.get("path"), str):
                found.append(value["path"])
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(json.loads(path.read_text()))
    return sorted(set(found))


# --- csv_dataset -------------------------------------------------------------


def test_a_csv_dataset_is_a_checked_recording_no_project_holds_yet() -> None:
    source = _simulation()
    assert isinstance(source.spec, ss.RecordingSpec)
    assert all(part.known_count() == 5 for part in source.spec.tables[0].parts)
    project = LimelightProject(title="t", authors=["a"])
    assert project.datasets == ()
    assert project.add_dataset(source) is source
    assert project.add_dataset(source) is source
    assert project.datasets == (source,)


def test_a_second_dataset_under_a_taken_id_is_refused() -> None:
    project = LimelightProject(title="t", authors=["a"])
    project.add_dataset(_simulation())
    with pytest.raises(ValueError, match="already has other data called 'population-simulation'"):
        project.add_dataset(_simulation(prey=[*PREY[:-1], 7.0]))
    with pytest.raises(ValueError, match="already has other data"):
        project.add_dataset(csv_dataset(id="population-simulation", arrays={"x": [1.0]}))


def test_a_recording_spec_is_added_as_it_is() -> None:
    project = LimelightProject(title="t", authors=["a"])
    added = project.add_dataset(_simulation().spec)
    assert added.id == "population-simulation"


# --- writing and reading ----------------------------------------------------


def test_every_column_reads_back_as_seriessource_types(tmp_path: Path) -> None:
    package = read_dataset(write_dataset(_simulation(), tmp_path / "sim.ssrec"))
    assert package.id == "population-simulation"
    assert package.columns == ["time", "prey", "count", "delta", "alive", "region", "note", "gap"]
    assert package["time"].tolist() == TIMES
    assert package["prey"].tolist() == PREY
    assert package["count"].dtype == np.int64 and package["count"].tolist() == [1, 2, 3, 4, 5]
    assert np.isnan(package["delta"][3]) and package["delta"][[0, 1, 2, 4]].tolist() == [-1, 0, 1, 2]
    # 7.1: a boolean is uint8 0 or 1.
    assert package["alive"].dtype == np.uint8 and package["alive"].tolist() == [1, 0, 1, 1, 0]
    assert package["region"].tolist() == ["North", "South", "East", "West", "North"]
    assert package["note"].tolist() == ["a", None, "c,d", 'say "hi"', "e"]
    assert np.isnan(package["gap"][1]) and package["gap"][2] == 2.5
    assert package.column("time").unit == "cycles"
    assert package.spec.provenance["origin"] == "Synthetic"


def test_a_saved_dataset_is_an_ssrec_beside_its_csv(tmp_path: Path) -> None:
    path = write_dataset(_simulation(), tmp_path / "sim.ssrec")
    assert sorted(item.name for item in tmp_path.iterdir()) == ["sim.csv", "sim.ssrec"]
    assert _saved_files(path) == ["sim.csv"]  # relative to the .ssrec (4.1)


def test_a_column_is_the_same_read_only_array_every_time(tmp_path: Path) -> None:
    package = read_dataset(write_dataset(_simulation(), tmp_path / "sim.ssrec"))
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
    package = read_dataset(write_dataset(source, tmp_path / "days.ssrec"))
    assert package["day"].dtype.kind == "M"
    assert str(package["day"][1].astype("datetime64[D]")) == "2024-02-29"


def test_the_same_dataset_writes_the_same_bytes(tmp_path: Path) -> None:
    first = write_dataset(_simulation(), tmp_path / "a" / "sim.ssrec")
    second = write_dataset(_simulation(), tmp_path / "b" / "sim.ssrec")
    assert {p.name: p.read_bytes() for p in first.parent.iterdir()} == {
        p.name: p.read_bytes() for p in second.parent.iterdir()
    }


def test_a_new_title_is_the_same_data(tmp_path: Path) -> None:
    base = read_dataset(write_dataset(_simulation(), tmp_path / "a.ssrec"))
    retitled = read_dataset(write_dataset(_simulation(title="Renamed"), tmp_path / "b.ssrec"))
    changed = read_dataset(write_dataset(_simulation(prey=[*PREY[:-1], 7.0]), tmp_path / "c.ssrec"))
    assert retitled.data_sha256 == base.data_sha256
    assert changed.data_sha256 != base.data_sha256
    assert len(base.data_sha256) == 64


def test_a_dataset_is_saved_as_an_ssrec(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="saved as an .ssrec"):
        write_dataset(_simulation(), tmp_path / "sim.csv")
    write_dataset(_simulation(), tmp_path / "sim.ssrec")
    with pytest.raises(FileExistsError):
        write_dataset(_simulation(), tmp_path / "sim.ssrec")
    write_dataset(_simulation(), tmp_path / "sim.ssrec", overwrite=True)


def test_an_unchecked_ssrec_is_refused(tmp_path: Path) -> None:
    path = write_dataset(_simulation(), tmp_path / "sim.ssrec")
    spec = ss.load(path)
    table = spec.tables[0]
    unchecked = replace(spec, tables=[replace(table, parts=[
        replace(part, arrays={name: replace(a, check=None) for name, a in part.arrays.items()}, row_count=None)
        for part in table.parts
    ])])
    unchecked.save(path)
    with pytest.raises(LimelightError, match="check"):
        read_dataset(path)


# --- HDF5 -------------------------------------------------------------------


def test_an_hdf_dataset_reads_its_columns(tmp_path: Path) -> None:
    package = read_dataset(write_dataset(_hdf(_h5(tmp_path / "rec.h5")), tmp_path / "out" / "rec.ssrec"))
    assert package.columns == ["v", "second"]
    assert package["v"].tolist() == list(np.arange(50, dtype=float))
    assert package["second"].tolist() == list(np.arange(1, 100, 2, dtype=float))


def test_a_saved_hdf_dataset_names_its_file_where_it_is(tmp_path: Path) -> None:
    h5 = _h5(tmp_path / "data" / "rec.h5")
    path = write_dataset(_hdf(h5), tmp_path / "out" / "rec.ssrec")
    assert sorted(item.name for item in path.parent.iterdir()) == ["rec.ssrec"]
    assert _saved_files(path) == ["../data/rec.h5"]


def test_a_relative_hdf5_path_is_the_working_folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    _h5(tmp_path / "data" / "rec.h5")
    package = read_dataset(write_dataset(_hdf(Path("data/rec.h5")), tmp_path / "out" / "rec.ssrec"))
    assert package["v"][3] == 3.0


def test_a_file_that_changed_fails_verify(tmp_path: Path) -> None:
    h5 = _h5(tmp_path / "rec.h5")
    path = write_dataset(_hdf(h5), tmp_path / "rec.ssrec")
    _h5(h5, offset=1.0)
    with pytest.raises(LimelightError, match="dataset 'recording'"):
        verify_datasets({"recording": read_dataset(path).spec})


def test_changed_csv_data_fails_when_read(tmp_path: Path) -> None:
    path = write_dataset(_simulation(), tmp_path / "sim.ssrec")
    csv_path = tmp_path / "sim.csv"
    csv_path.write_bytes(csv_path.read_bytes().replace(b"10.0", b"11.0"))
    with pytest.raises(ss.SourceChangedError):
        read_dataset(path)["prey"]


# --- into a project ---------------------------------------------------------


@pytest.mark.parametrize("name", ["report.llf", "report.limelight"])
def test_a_shared_dataset_goes_into_a_project(tmp_path: Path, name: str) -> None:
    path = write_dataset(_simulation(), tmp_path / "shared" / "sim.ssrec")
    project = LimelightProject(title="report", authors=["Test"])
    added = project.add_dataset(read_dataset(path))
    assert project.add_dataset(read_dataset(path)) is added
    assert project.datasets == (added,)

    manifest, datasets = _written_manifest(project, tmp_path / name)
    assert manifest["datasets"] == ["datasets/population-simulation.ssrec"]
    assert datasets["population-simulation"].identity() == added.spec.identity()


def test_another_dataset_under_the_same_id_is_refused(tmp_path: Path) -> None:
    first = write_dataset(_simulation(), tmp_path / "a.ssrec")
    other = write_dataset(_simulation(prey=[*PREY[:-1], 7.0]), tmp_path / "b.ssrec")
    project = LimelightProject(title="report", authors=["Test"])
    project.add_dataset(read_dataset(first))
    with pytest.raises(ValueError, match="already has other data called 'population-simulation'"):
        project.add_dataset(read_dataset(other))


def test_a_folder_project_names_an_outside_file_and_bundles_into_a_zip(tmp_path: Path) -> None:
    h5 = _h5(tmp_path / "data" / "rec.h5")
    project = LimelightProject(title="report", authors=["Test"])
    project.add_dataset(read_dataset(write_dataset(_hdf(h5), tmp_path / "build" / "rec.ssrec")))
    report = project.write(tmp_path / "out" / "report.llf")
    assert _saved_files(report / "datasets" / "recording.ssrec") == ["../../../data/rec.h5"]
    assert cli.main(["verify", str(report)]) == 0
    assert cli.main(["bundle", str(report)]) == 0
    bundled = tmp_path / "out" / "report.limelight"
    os.rename(h5, tmp_path / "moved.h5")
    assert cli.main(["verify", str(bundled)]) == 0


def test_the_package_ids_must_be_unique(tmp_path: Path) -> None:
    project = LimelightProject(title="report", authors=["Test"])
    project.add_dataset(_simulation())
    report = project.write(tmp_path / "report.llf")
    copy = report / "datasets" / "copy.ssrec"
    copy.write_bytes((report / "datasets" / "population-simulation.ssrec").read_bytes())
    dhall = report / "project.dhall"
    dhall.write_text(dhall.read_text().replace(
        '"datasets/population-simulation.ssrec"', '"datasets/population-simulation.ssrec", "datasets/copy.ssrec"'))
    with open_limelight(report) as package:
        with pytest.raises(LimelightError, match="population-simulation"):
            package.datasets()


def test_a_column_knows_its_dataset_and_nothing_else_keeps_the_dataset(tmp_path: Path) -> None:
    import gc
    import weakref

    path = write_dataset(csv_dataset(id="d", arrays={"v": [1.0, 2.0, 3.0]}), tmp_path / "d.ssrec")
    dataset = read_dataset(path)
    values = dataset["v"]
    held = weakref.ref(dataset)
    del dataset
    gc.collect()
    found = column_of(values)
    assert found is not None and found[0] is held() and found[1] == "v"
    # A slice, or a result computed from it, is values only.
    assert column_of(values[1:]) is None and column_of(values * 2) is None
    del values, found
    gc.collect()
    assert held() is None
