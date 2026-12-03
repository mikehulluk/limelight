"""Local hdf sources and package suffixes (doc/design/incremental-building.md, Phase 1).

A `.llf.local` folder may name HDF5 files on this computer rather than hold
them; `LL bundle` copies them in. A local reference is untrusted input when
read: only a package opened as `.llf.local` may have one, network paths are
refused before anything is opened, only regular files are read, and the size
and SHA-256 are always checked.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import warnings
import zipfile
from pathlib import Path

import h5py
import numpy as np
import pytest

from limelight import cli, local_files, remote_files
from limelight.bundle import bundle
from limelight.hdf_sources import hdf_file_path, verify_hdf_sources
from limelight.local_files import LocalFileError, is_network_path
from limelight.reader import LimelightError, open_limelight
from limelight.remote_files import RemoteFile
from limelight.semantic import validate_manifest_semantics
from limelight.writer import Index, LimelightProject, hdf_array

N = 1000
URL = "https://data.example.org/recordings/rec.h5"


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMELIGHT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv(remote_files.DOWNLOAD_DIR_ENV, str(tmp_path / "downloads"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)


def _h5(path: Path, *, offset: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as handle:
        handle["/v"] = np.arange(N, dtype=np.float64) + offset
    return path


def _project(**source) -> LimelightProject:
    project = LimelightProject(title="local", authors=["Test"])
    project.add_hdf_dataset(id="rec", y_arrays=[hdf_array("v", "/v")], index=Index.regular_int(0, 1), **source)
    return project


def _local_package(tmp_path: Path, *, data: str = "data/rec.h5", name: str = "build/report.llf.local") -> Path:
    _h5(tmp_path / data)
    return _project(local_path=data).write_folder(tmp_path / name)


def _manifest(package_path: Path) -> dict:
    with open_limelight(package_path) as package:
        return package.manifest_json()


def _source(manifest: dict) -> dict:
    return next(source for source in manifest["sources"] if source["id"] == "rec")


def _set_local_path(package_path: Path, new_path: str) -> None:
    manifest_file = package_path / "project.dhall"
    old_path = _source(_manifest(package_path))["local"]["path"]
    text = manifest_file.read_text(encoding="utf-8")
    manifest_file.write_text(text.replace(f'"{old_path}"', f'"{new_path}"'), encoding="utf-8")


def _resolve(package_path: Path) -> Path:
    with open_limelight(package_path) as package:
        return hdf_file_path(package, _source(package.manifest_json()))


# --- suffixes ---------------------------------------------------------------


def test_a_llf_folder_and_a_llf_local_folder_open(tmp_path: Path) -> None:
    _h5(tmp_path / "rec.h5")
    plain = _project(hdf5_path="rec.h5").write_folder(tmp_path / "plain.llf")
    local = _project(local_path="rec.h5").write_folder(tmp_path / "local.llf.local")
    for package_path in (plain, local):
        validate_manifest_semantics(_manifest(package_path))


def test_a_ll_folder_still_works_but_is_deprecated(tmp_path: Path) -> None:
    _h5(tmp_path / "rec.h5")
    with pytest.warns(DeprecationWarning, match=r"\.ll folder is deprecated"):
        folder = _project(hdf5_path="rec.h5").write_folder(tmp_path / "old.ll")
    with pytest.warns(DeprecationWarning, match=r"\.ll folder is deprecated"):
        package = open_limelight(folder)
    package.close()


def test_a_ll_zip_is_not_deprecated(tmp_path: Path) -> None:
    _h5(tmp_path / "rec.h5")
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        archive = _project(hdf5_path="rec.h5").write_archive(tmp_path / "new.ll")
        open_limelight(archive).close()


@pytest.mark.parametrize("name", ["x.llf", "x.llf.local"])
def test_write_archive_refuses_a_folder_name(tmp_path: Path, name: str) -> None:
    _h5(tmp_path / "rec.h5")
    with pytest.raises(ValueError, match="folder names"):
        _project(hdf5_path="rec.h5").write_archive(tmp_path / name)


def test_a_llf_local_folder_can_be_overwritten(tmp_path: Path) -> None:
    _h5(tmp_path / "rec.h5")
    project = _project(local_path="rec.h5")
    project.write_folder(tmp_path / "r.llf.local")
    project.write_folder(tmp_path / "r.llf.local", overwrite=True)


# --- writing ----------------------------------------------------------------


def test_the_manifest_names_the_file_rather_than_holding_it(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    data = tmp_path / "data" / "rec.h5"
    local = _source(_manifest(package_path))["local"]
    assert local["path"] == "../data/rec.h5"
    assert local["sha256"] == hashlib.sha256(data.read_bytes()).hexdigest()
    assert int(local["sizeBytes"]) == data.stat().st_size
    assert not (package_path / "data" / "rec.h5").exists()


def test_an_absolute_local_path_is_stored_as_given(tmp_path: Path) -> None:
    data = _h5(tmp_path / "rec.h5")
    package_path = _project(local_path=data).write_folder(tmp_path / "r.llf.local")
    assert _source(_manifest(package_path))["local"]["path"] == str(data)


@pytest.mark.parametrize("name", ["report.llf", "report", "report.limelight"])
def test_only_a_llf_local_folder_may_name_local_files(tmp_path: Path, name: str) -> None:
    _h5(tmp_path / "rec.h5")
    with pytest.raises(ValueError, match=r"references local files.*\.llf\.local"):
        _project(local_path="rec.h5").write_folder(tmp_path / name)


def test_a_source_is_either_local_or_remote(tmp_path: Path) -> None:
    data = _h5(tmp_path / "rec.h5")
    body = data.read_bytes()
    remote = RemoteFile(url=URL, sha256=hashlib.sha256(body).hexdigest(), size_bytes=len(body))
    with pytest.raises(ValueError, match="either local or remote"):
        _project(local_path=data, url=URL)
    with pytest.raises(ValueError, match="either local or remote"):
        _project(local_path=data, remote=remote, shapes={"/v": ("f8", N)})
    with pytest.raises(ValueError, match="exactly one of hdf5_path, remote and local_path"):
        _project(local_path=data, hdf5_path=data)


@pytest.mark.parametrize("path", [r"\\host\share\rec.h5", "//host/share/rec.h5", "https://host/rec.h5"])
def test_the_writer_refuses_a_network_local_path(path: str) -> None:
    with pytest.raises(ValueError, match="network path or URL"):
        _project(local_path=path)


def test_a_file_changed_after_it_was_added_is_refused_at_write(tmp_path: Path) -> None:
    data = _h5(tmp_path / "rec.h5")
    project = _project(local_path=data)
    _h5(data, offset=1.0)
    with pytest.raises(LimelightError, match="changed since it was added"):
        project.write_folder(tmp_path / "r.llf.local")


def test_a_plain_llf_may_still_name_remote_files(tmp_path: Path) -> None:
    data = _h5(tmp_path / "rec.h5")
    package_path = _project(hdf5_path=data, url=URL).write_folder(tmp_path / "r.llf")
    assert _source(_manifest(package_path))["remote"]["url"] == URL


def test_the_digest_cache_saves_hashing_an_unchanged_file_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _h5(tmp_path / "rec.h5")
    opened: list[str] = []
    real_open = open

    def counting_open(path, *args, **kwargs):
        opened.append(str(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(local_files, "open", counting_open, raising=False)
    project = _project(local_path=data)
    project.write_folder(tmp_path / "a.llf.local")
    project.write_folder(tmp_path / "b.llf.local")
    assert opened == [str(data)]

    os.utime(data, ns=(data.stat().st_atime_ns, data.stat().st_mtime_ns + 1_000_000_000))
    project.write_folder(tmp_path / "c.llf.local")
    assert len(opened) == 2


# --- reading ----------------------------------------------------------------


def test_a_local_file_is_read_where_it_is(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    assert _resolve(package_path) == tmp_path / "build" / ".." / "data" / "rec.h5"
    with open_limelight(package_path) as package:
        assert verify_hdf_sources(package, package.manifest_json()) == []


def test_a_relative_path_written_from_one_directory_reads_from_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_path = _local_package(tmp_path)
    elsewhere = tmp_path / "somewhere" / "else"
    elsewhere.mkdir(parents=True)
    monkeypatch.chdir(elsewhere)
    assert _resolve(package_path).resolve() == (tmp_path / "data" / "rec.h5").resolve()


def test_a_package_and_its_data_move_together(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "old").mkdir()
    monkeypatch.chdir(tmp_path / "old")
    _local_package(tmp_path / "old")
    monkeypatch.chdir(tmp_path)
    shutil.move(tmp_path / "old", tmp_path / "new")
    package_path = tmp_path / "new" / "build" / "report.llf.local"
    assert _resolve(package_path).resolve() == (tmp_path / "new" / "data" / "rec.h5").resolve()


def test_a_local_entry_in_a_plain_llf_makes_the_package_corrupt(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    renamed = package_path.with_name("report.llf")
    shutil.copytree(package_path, renamed)
    with pytest.raises(LocalFileError, match="not a .llf.local folder.*corrupt"):
        _resolve(renamed)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_link_named_llf_to_a_local_package_is_a_plain_llf(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    link = package_path.with_name("report.llf")
    link.symlink_to(package_path.name, target_is_directory=True)
    with pytest.raises(LocalFileError, match="corrupt"):
        _resolve(link)


def test_a_zip_cannot_name_local_files(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    archive = tmp_path / "report.llf.local.limelight"
    with zipfile.ZipFile(archive, "w") as handle:
        for item in package_path.rglob("*"):
            if item.is_file():
                handle.write(item, item.relative_to(package_path))
    with pytest.raises(LocalFileError, match="corrupt"):
        _resolve(archive)


@pytest.mark.parametrize(
    "path",
    [
        r"\\host\share\rec.h5",
        "//host/share/rec.h5",
        r"\\?\UNC\host\share\rec.h5",
        r"\\?\unc\host\share\rec.h5",
        r"\\.\pipe\rec",
        "file:///data/rec.h5",
        "https://host/rec.h5",
    ],
)
def test_a_network_path_is_refused_without_being_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    package_path = _local_package(tmp_path)
    _set_local_path(package_path, path.replace("\\", "\\\\"))
    assert is_network_path(path)
    with pytest.raises(LimelightError, match="network path or URL"):
        validate_manifest_semantics(_manifest(package_path))

    def refuse(*args, **kwargs):
        raise AssertionError("a network path was opened")

    monkeypatch.setattr(local_files, "require_regular_file", refuse)
    monkeypatch.setattr(local_files, "file_sha256", refuse)
    with pytest.raises(LocalFileError, match="network path or URL"):
        _resolve(package_path)


@pytest.mark.parametrize("path", ["C:\\data\\rec.h5", "/data/rec.h5", "../data/rec.h5", "rec.h5"])
def test_ordinary_paths_are_not_network_paths(path: str) -> None:
    assert not is_network_path(path)


def test_a_directory_is_not_read(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    (tmp_path / "a-folder").mkdir()
    _set_local_path(package_path, "../a-folder")
    with pytest.raises(LocalFileError, match="not a regular file"):
        _resolve(package_path)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_a_fifo_is_not_read(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    os.mkfifo(tmp_path / "a-fifo")
    _set_local_path(package_path, "../a-fifo")
    with pytest.raises(LocalFileError, match="not a regular file"):
        _resolve(package_path)


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    (tmp_path / "data" / "rec.h5").unlink()
    with pytest.raises(LocalFileError, match="no file at"):
        _resolve(package_path)


def test_a_file_of_the_wrong_size_is_refused(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    with open(tmp_path / "data" / "rec.h5", "ab") as handle:
        handle.write(b"more")
    with pytest.raises(LocalFileError, match="bytes, not the"):
        _resolve(package_path)


def test_a_file_with_the_wrong_digest_is_refused(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    _h5(tmp_path / "data" / "rec.h5", offset=1.0)  # same size, other bytes
    with pytest.raises(LocalFileError, match="SHA-256"):
        _resolve(package_path)


def test_a_private_file_cannot_be_read_out_without_its_digest(tmp_path: Path) -> None:
    """A hostile manifest can name any path, but not the digest of a file it has not seen."""
    package_path = _local_package(tmp_path)
    secret = tmp_path / "secret.h5"
    secret.write_bytes(b"x" * (tmp_path / "data" / "rec.h5").stat().st_size)
    _set_local_path(package_path, str(secret))
    with pytest.raises(LocalFileError, match="SHA-256"):
        _resolve(package_path)


def test_a_source_with_both_remote_and_local_is_refused(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    manifest = _manifest(package_path)
    local = _source(manifest)["local"]
    _source(manifest)["remote"] = {"url": URL, "sha256": local["sha256"], "sizeBytes": local["sizeBytes"]}
    with pytest.raises(LimelightError, match="both a remote and a local file"):
        validate_manifest_semantics(manifest)


# --- verify and bundle ------------------------------------------------------


def test_ll_verify_refuses_a_local_package(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    package_path = _local_package(tmp_path)
    assert cli.main(["verify", str(package_path)]) == 1
    assert "cannot be verified; bundle it first" in capsys.readouterr().out


def test_ll_bundle_makes_a_self_contained_llf(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    package_path = _local_package(tmp_path)
    assert cli.main(["bundle", str(package_path)]) == 0
    bundled = package_path.with_name("report.llf")
    assert (bundled / "data" / "rec.h5").read_bytes() == (tmp_path / "data" / "rec.h5").read_bytes()
    source = _source(_manifest(bundled))
    assert source.get("local") is None
    assert source["fileFingerprints"] == _source(_manifest(package_path))["fileFingerprints"]

    (tmp_path / "data" / "rec.h5").unlink()  # the bundle no longer needs it
    capsys.readouterr()
    assert cli.main(["verify", str(bundled)]) == 0
    assert f"OK {bundled}" in capsys.readouterr().out


def test_ll_bundle_can_write_a_zip(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    archive = bundle(package_path, tmp_path / "report.limelight")
    with open_limelight(archive) as package:
        source = _source(package.manifest_json())
        assert source.get("local") is None
        assert hdf_file_path(package, source).read_bytes() == (tmp_path / "data" / "rec.h5").read_bytes()


def test_ll_bundle_refuses_a_changed_file(tmp_path: Path) -> None:
    package_path = _local_package(tmp_path)
    _h5(tmp_path / "data" / "rec.h5", offset=1.0)
    with pytest.raises(LocalFileError, match="SHA-256"):
        bundle(package_path)
    assert not package_path.with_name("report.llf").exists()


def test_ll_bundle_leaves_remote_files_remote(tmp_path: Path) -> None:
    _h5(tmp_path / "data" / "rec.h5")
    remote_data = _h5(tmp_path / "remote.h5", offset=2.0)
    project = _project(local_path="data/rec.h5")
    project.add_hdf_dataset(
        id="far", y_arrays=[hdf_array("v", "/v")], index=Index.regular_int(0, 1), hdf5_path=remote_data, url=URL
    )
    package_path = project.write_folder(tmp_path / "build" / "report.llf.local")
    bundled = bundle(package_path)
    far = next(source for source in _manifest(bundled)["sources"] if source["id"] == "far")
    assert far["remote"]["url"] == URL
    assert not (bundled / far["path"]).exists()


def test_ll_bundle_zips_a_plain_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _h5(tmp_path / "rec.h5")
    plain = _project(hdf5_path="rec.h5").write_folder(tmp_path / "r.llf")
    assert cli.main(["bundle", str(plain)]) == 0
    archive = tmp_path / "r.limelight"
    with open_limelight(archive) as package:
        source = _source(package.manifest_json())
        assert hdf_file_path(package, source).read_bytes() == (tmp_path / "rec.h5").read_bytes()
    capsys.readouterr()
    assert cli.main(["verify", str(archive)]) == 0


def test_ll_bundle_only_bundles_a_folder_and_not_onto_itself(tmp_path: Path) -> None:
    _h5(tmp_path / "rec.h5")
    plain = _project(hdf5_path="rec.h5").write_folder(tmp_path / "r.llf")
    archive = bundle(plain)
    with pytest.raises(LimelightError, match="only a"):
        bundle(archive, tmp_path / "again.llf")
    with pytest.raises(LimelightError, match="onto itself"):
        bundle(plain, plain, overwrite=True)


def test_write_archive_bundles_local_files(tmp_path: Path) -> None:
    data = _h5(tmp_path / "rec.h5")
    archive = _project(local_path="rec.h5").write_archive(tmp_path / "r.limelight")
    with open_limelight(archive) as package:
        source = _source(package.manifest_json())
        assert source.get("local") is None
        assert hdf_file_path(package, source).read_bytes() == data.read_bytes()


@pytest.mark.parametrize("name", ["report.llf.local", "report.llf", "report.limelight"])
def test_a_proof_pdf_is_named_after_the_report(tmp_path: Path, name: str) -> None:
    from limelight.pdf_export import default_pdf_path

    assert default_pdf_path(tmp_path / name) == tmp_path / "report.pdf"


def _figure_package(tmp_path: Path) -> Path:
    from limelight.writer import TimeSeriesArtist

    _h5(tmp_path / "data" / "rec.h5")
    project = _project(local_path="data/rec.h5")
    project.add_line_figure(
        id="fig", title="Rec", data="rec", x="unused", y=[], time_series=[TimeSeriesArtist(data="rec", array="v")]
    )
    project.add_figure_view(id="view", ref="fig")
    project.set_story_markdown("# Report\n\n@figure(view)\n", base_dir=tmp_path)
    return project.write_folder(tmp_path / "build" / "report.llf.local")


def test_ll_pdf_proofs_a_local_package(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("PySide6")
    pytest.importorskip("typst")
    package_path = _figure_package(tmp_path)
    assert cli.main(["pdf", str(package_path)]) == 0
    assert "OK " in capsys.readouterr().out
    assert (tmp_path / "build" / "report.pdf").is_file()


def test_ll_pdf_fails_when_a_local_file_has_changed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("PySide6")
    pytest.importorskip("typst")
    package_path = _figure_package(tmp_path)
    _h5(tmp_path / "data" / "rec.h5", offset=1.0)
    assert cli.main(["pdf", str(package_path)]) == 1
    out = capsys.readouterr().out
    assert "FAILED " in out and "1 figure(s) could not be drawn" in out
    assert "SHA-256" in out
