"""Where a package's data is (15.2): a `.limelight` zip holds every file its
datasets name and is loaded confined (`confine=True`); a `.llf` folder may
name a build's files where they are (`confine="checked"`: every array has
block checks); `LL bundle` makes a folder self-contained. A `url` file is
portable as it is. The `.local` names are gone."""

from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

import h5py
import numpy as np
import pytest
import seriessource as ss

from limelight import Figure, cli
from limelight.bundle import bundle
from limelight.reader import LimelightError, open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import LimelightProject, csv_dataset, hdf_array, hdf_dataset
from conftest import view_of

N = 64
URL = "https://data.example.org/rec.h5"


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)


def _h5(path: Path, *, offset: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as handle:
        handle["/v"] = np.arange(N, dtype=np.float64) + offset
    return path


def _project(path: Path, **source) -> LimelightProject:
    project = LimelightProject(title="files", authors=["Test"])
    project.add_dataset(hdf_dataset(id="rec", hdf5_path=path, y_arrays=[hdf_array("v", "/v")], **source))
    return project


def _folder(tmp_path: Path) -> Path:
    return _project(_h5(tmp_path / "data" / "rec.h5")).write(tmp_path / "build" / "report.llf")


def _rec(package_path: Path) -> ss.RecordingSpec:
    with open_limelight(package_path) as package:
        manifest = package.manifest_json()
        datasets = package.datasets()
        figures = package.figures()
        validate_manifest_semantics(manifest, datasets, figures)
        return datasets["rec"]


# --- names ------------------------------------------------------------------


@pytest.mark.parametrize("name", ["r.limelight"])
def test_write_makes_a_zip_of_a_zip_name(tmp_path: Path, name: str) -> None:
    archive = _project(_h5(tmp_path / "rec.h5")).write(tmp_path / name)
    assert zipfile.is_zipfile(archive)
    with zipfile.ZipFile(archive) as handle:
        assert {"datasets/rec.ssrec", "datasets/rec.h5"} <= set(handle.namelist())
    _rec(archive)


def test_write_makes_a_folder_of_a_folder_name(tmp_path: Path) -> None:
    assert _project(_h5(tmp_path / "rec.h5")).write(tmp_path / "r.llf").is_dir()


@pytest.mark.parametrize("name", ["r.llf.local", "r.lldsf", "results"])
def test_only_a_package_name_is_written(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="a report is named"):
        _project(_h5(tmp_path / "rec.h5")).write(tmp_path / name)
    assert not (tmp_path / name).exists()


def test_a_failed_write_leaves_the_last_package(tmp_path: Path) -> None:
    target = _project(_h5(tmp_path / "rec.h5")).write(tmp_path / "r.llf")
    before = sorted(path.relative_to(target) for path in target.rglob("*"))
    project = _project(_h5(tmp_path / "rec.h5"))
    project.set_story_markdown("![](figure:missing)\n")
    with pytest.raises(Exception):
        project.write(target, overwrite=True)
    assert sorted(path.relative_to(target) for path in target.rglob("*")) == before


# --- a folder names files where they are ------------------------------------


def test_a_folder_names_a_build_file_rather_than_holding_it(tmp_path: Path) -> None:
    package_path = _folder(tmp_path)
    assert sorted(item.name for item in (package_path / "datasets").iterdir()) == ["rec.ssrec"]
    [file] = _rec(package_path).files()
    assert Path(file).resolve() == (tmp_path / "data" / "rec.h5").resolve()


def test_a_written_csv_is_held_in_the_folder(tmp_path: Path) -> None:
    project = LimelightProject(title="files", authors=["Test"])
    project.add_dataset(csv_dataset(id="small", arrays={"v": [1.0, 2.0]}))
    package_path = project.write(tmp_path / "r.llf")
    assert sorted(item.name for item in (package_path / "datasets").iterdir()) == ["small.csv", "small.ssrec"]


def test_a_package_and_its_data_move_together(tmp_path: Path) -> None:
    _folder(tmp_path)
    target = tmp_path / "moved"
    target.mkdir()
    os.rename(tmp_path / "build", target / "build")
    os.rename(tmp_path / "data", target / "data")
    assert _rec(target / "build" / "report.llf").id == "rec"


def test_a_missing_file_is_refused_when_read(tmp_path: Path) -> None:
    package_path = _folder(tmp_path)
    (tmp_path / "data" / "rec.h5").unlink()
    with open_limelight(package_path) as package:
        spec = package.datasets()["rec"]
        with pytest.raises(ss.SourceMissingError):
            spec.verify()


def test_a_changed_file_fails_verify(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    package_path = _folder(tmp_path)
    _h5(tmp_path / "data" / "rec.h5", offset=1.0)
    assert cli.main(["verify", str(package_path)]) == 1
    assert "rec" in capsys.readouterr().out


def test_an_unchecked_dataset_is_refused_when_the_package_opens(tmp_path: Path) -> None:
    package_path = _folder(tmp_path)
    ssrec = package_path / "datasets" / "rec.ssrec"
    spec = ss.load(ssrec)
    unchecked = ss.RecordingSpec(spec.id, [
        ss.Table(table.name, list(table.columns),
                 [ss.Part(arrays={name: array if isinstance(array, ss.Range) else ss.Hdf5(array.file, array.dataset)
                                  for name, array in part.arrays.items()})
                  for part in table.parts], x=table.x)
        for table in spec.tables
    ])
    unchecked.save(ssrec)
    with open_limelight(package_path) as package:
        # Unchecked, a file outside the folder is refused (4.1).
        with pytest.raises(LimelightError, match="leads out"):
            package.datasets()


# --- a zip holds every file -------------------------------------------------


def test_a_zip_naming_a_file_outside_it_is_refused(tmp_path: Path) -> None:
    package_path = _folder(tmp_path)
    archive = tmp_path / "hand-made.limelight"
    with zipfile.ZipFile(archive, "w") as handle:
        for item in sorted(package_path.rglob("*")):
            if item.is_file():
                handle.write(item, item.relative_to(package_path).as_posix())
    with open_limelight(archive) as package:
        with pytest.raises(LimelightError, match="leads out"):
            package.datasets()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_link_out_of_a_bundled_folder_is_refused(tmp_path: Path) -> None:
    archive = _project(_h5(tmp_path / "rec.h5")).write(tmp_path / "r.limelight")
    folder = tmp_path / "unpacked.llf"
    with zipfile.ZipFile(archive) as handle:
        handle.extractall(folder)
    copy = folder / "datasets" / "rec.h5"
    copy.unlink()
    copy.symlink_to(tmp_path / "rec.h5")
    # A folder allows a checked file outside it, so the link reads...
    assert _rec(folder).id == "rec"
    # ...but bundled, the file's bytes are copied in, not the link.
    bundled = bundle(folder)
    with zipfile.ZipFile(bundled) as handle:
        info = handle.getinfo("datasets/rec.h5")
        assert info.file_size == (tmp_path / "rec.h5").stat().st_size


# --- LL bundle --------------------------------------------------------------


def test_ll_bundle_makes_a_self_contained_zip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    package_path = _folder(tmp_path)
    assert cli.main(["bundle", str(package_path)]) == 0
    bundled = package_path.with_name("report.limelight")
    (tmp_path / "data" / "rec.h5").unlink()  # the bundle no longer needs it
    capsys.readouterr()
    assert cli.main(["verify", str(bundled)]) == 0
    assert f"OK {bundled}" in capsys.readouterr().out
    assert _rec(bundled).identity() is not None


def test_ll_bundle_can_write_a_folder(tmp_path: Path) -> None:
    package_path = _folder(tmp_path)
    copy = bundle(package_path, tmp_path / "copy.llf")
    assert sorted(item.name for item in (copy / "datasets").iterdir()) == ["rec.h5", "rec.ssrec"]
    (tmp_path / "data" / "rec.h5").unlink()
    assert _rec(copy).id == "rec"


def test_ll_bundle_keeps_the_identity_and_the_signatures(tmp_path: Path) -> None:
    from limelight.signing import generate_ed25519_keypair, verify_manifest_signatures

    key, _ = generate_ed25519_keypair()
    package_path = _project(_h5(tmp_path / "data" / "rec.h5"), signers=[("alice", key)]).write(tmp_path / "r.llf")
    before = _rec(package_path).identity()
    bundled = bundle(package_path)
    assert _rec(bundled).identity() == before
    with open_limelight(bundled) as package:
        manifest = package.manifest_json()
        [check] = verify_manifest_signatures(package, manifest, package.datasets())
    assert check.ok


def test_ll_bundle_copies_a_growing_file_only_up_to_its_extent(tmp_path: Path) -> None:
    project = LimelightProject(title="files", authors=["Test"])
    project.add_dataset(csv_dataset(id="small", arrays={"v": [1.0, 2.0, 3.0]}))
    package_path = project.write(tmp_path / "r.llf")
    csv = package_path / "datasets" / "small.csv"
    size = csv.stat().st_size
    with csv.open("a") as handle:
        handle.write("4.0\n5.0\n")
    bundled = bundle(package_path, tmp_path / "copy.llf")
    assert (bundled / "datasets" / "small.csv").stat().st_size == size


def test_ll_bundle_refuses_a_changed_file(tmp_path: Path) -> None:
    package_path = _folder(tmp_path)
    _h5(tmp_path / "data" / "rec.h5", offset=1.0)
    with pytest.raises((LimelightError, ss.Error)):
        bundle(package_path)
    assert not package_path.with_name("report.limelight").exists()


def test_writing_a_limelight_verifies_every_copy_and_writes_nothing_unverified(tmp_path: Path) -> None:
    # The file changes after its dataset was checked: the zip, which copies
    # it, refuses it rather than holding data its checks do not describe.
    project = _project(_h5(tmp_path / "data" / "rec.h5"))
    _h5(tmp_path / "data" / "rec.h5", offset=1.0)
    with pytest.raises(LimelightError, match="rec"):
        project.write(tmp_path / "r.limelight")
    assert not (tmp_path / "r.limelight").exists()


def test_a_folder_names_a_changed_file_without_copying_it(tmp_path: Path) -> None:
    # A folder copies nothing of a file the script named, so it writes; verify finds the change.
    project = _project(_h5(tmp_path / "data" / "rec.h5"))
    _h5(tmp_path / "data" / "rec.h5", offset=1.0)
    package_path = project.write(tmp_path / "r.llf")
    assert sorted(item.name for item in (package_path / "datasets").iterdir()) == ["rec.ssrec"]
    assert cli.main(["verify", str(package_path)]) == 1


def test_a_pfig_verifies_the_copies_it_holds(tmp_path: Path) -> None:
    from limelight import Figure

    data = _h5(tmp_path / "data" / "rec.h5")
    figure = Figure.line(id="f", title="f", data=hdf_dataset(id="rec", hdf5_path=data, y_arrays=[hdf_array("v", "/v")]),
                         x="", artists=["v"])
    _h5(data, offset=1.0)
    with pytest.raises(LimelightError):
        figure.write_pfig(tmp_path / "f.pfig")
    assert not (tmp_path / "f.pfig").exists()


def test_ll_bundle_leaves_url_files_remote(tmp_path: Path) -> None:
    project = _project(_h5(tmp_path / "data" / "rec.h5"))
    project.add_dataset(hdf_dataset(
        id="far", y_arrays=[hdf_array("v", "/v")],
        hdf5_path=_h5(tmp_path / "remote.h5", offset=2.0), url=URL,
    ))
    bundled = bundle(project.write(tmp_path / "build" / "report.llf"))
    with open_limelight(bundled) as package:
        far = package.datasets()["far"]
    [file] = far.urls()
    assert far.files() == [] and file.url == URL
    with zipfile.ZipFile(bundled) as handle:
        assert "datasets/far.h5" not in handle.namelist()


def test_ll_bundle_only_bundles_a_folder_and_not_onto_itself(tmp_path: Path) -> None:
    plain = _project(_h5(tmp_path / "rec.h5")).write(tmp_path / "r.llf")
    archive = bundle(plain)
    with pytest.raises(LimelightError, match="only a"):
        bundle(archive, tmp_path / "again.llf")
    with pytest.raises(LimelightError, match="onto itself"):
        bundle(plain, plain, overwrite=True)


# --- proofs -----------------------------------------------------------------


@pytest.mark.parametrize("name", ["report.llf", "report.limelight"])
def test_a_proof_pdf_is_named_after_the_report(tmp_path: Path, name: str) -> None:
    from limelight.pdf_export import default_pdf_path

    assert default_pdf_path(tmp_path / name) == tmp_path / "report.pdf"


def _figure_package(tmp_path: Path) -> Path:
    from limelight.writer import TimeSeriesArtist

    project = _project(_h5(tmp_path / "data" / "rec.h5"))
    project.add_figure(Figure.line(
        id="fig", title="Rec", data="rec", x="unused", artists=[TimeSeriesArtist(data="rec", array="v")]))
    project.add_figure_view(view_of(project, "fig", id="view"))
    project.set_story_markdown("# Report\n\n@figure(view)\n", base_dir=tmp_path)
    return project.write(tmp_path / "build" / "report.llf")


def test_ll_pdf_proofs_a_folder_naming_outside_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("typst")
    package_path = _figure_package(tmp_path)
    assert cli.main(["pdf", str(package_path)]) == 0
    assert "OK " in capsys.readouterr().out
    assert (tmp_path / "build" / "report.pdf").is_file()


def test_ll_pdf_fails_when_a_file_has_changed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("typst")
    package_path = _figure_package(tmp_path)
    _h5(tmp_path / "data" / "rec.h5", offset=1.0)
    assert cli.main(["pdf", str(package_path)]) == 1
    out = capsys.readouterr().out
    assert "FAILED " in out
    assert "rec" in out


def test_a_package_is_written_beside_its_place_and_then_takes_it(tmp_path: Path) -> None:
    from limelight.package_io import replacing

    target = tmp_path / "a.pfigf"
    target.mkdir()
    (target / "old").write_text("kept")
    with pytest.raises(RuntimeError), replacing(target, folder=True, overwrite=True) as staged:
        (staged / "new").write_text("half written")
        raise RuntimeError("stopped part way")
    assert [item.name for item in tmp_path.iterdir()] == ["a.pfigf"] and (target / "old").exists()
    with replacing(target, folder=True, overwrite=True) as staged:
        (staged / "new").write_text("whole")
    assert sorted(item.name for item in target.iterdir()) == ["new"]
