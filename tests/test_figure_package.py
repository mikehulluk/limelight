"""Figure packages: `.pfig`, `.pfigf` and `.pfigf.local` (incremental-building.md, Phase 3)."""

from __future__ import annotations

import gc
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

import h5py
import matplotlib

matplotlib.use("Agg")

import numpy as np
import pytest
from matplotlib import pyplot

import seriessource as ss

from limelight import cli, mpl_capture
from limelight.bundle import bundle
from limelight.figure_package import (
    FigurePackageError,
    decode,
    encode,
    read_figure_package,
)
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import (
    FigureContext,
    FigureView,
    LimelightProject,
    PageGeometry,
    hdf_array,
    hdf_dataset,
)

N = 1000


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)
    yield
    pyplot.close("all")


def _small_figure(figure_id: str = "sine") -> mpl_capture.CapturingFigure:
    x = np.linspace(0.0, 10.0, 50)
    fig, ax = mpl_capture.subplots(figsize=(6, 3))
    ax.plot(x, np.sin(x), "r-", label="sin")
    ax.set_xlabel("t")
    ax.legend()
    return fig.configure(id=figure_id, title="Sine")


def _large_figure(figure_id: str = "big") -> mpl_capture.CapturingFigure:
    x = np.arange(mpl_capture.LARGE_SERIES_POINTS, dtype=float)
    fig, ax = mpl_capture.subplots()
    ax.plot(x, np.sin(x / 1000.0))
    return fig.configure(id=figure_id, title="Big")


def _h5(path: Path, *, offset: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as handle:
        handle["/v"] = np.arange(N, dtype=np.float64) + offset
    return path


def _local_figure(data: str, figure_id: str = "rec") -> mpl_capture.CapturingFigure:
    source = hdf_dataset(id=f"{figure_id}-src", hdf5_path=data, y_arrays=[hdf_array("v", "/v")])
    fig, ax = mpl_capture.subplots()
    ax.series(source, "v")
    return fig.configure(id=figure_id, title="Recording")


def _project(*packages: Path) -> LimelightProject:
    project = LimelightProject(title="report", authors=["Test"])
    for package in packages:
        project.add_figure_package(package)
    return project


def _manifest(package_path: Path) -> dict:
    with open_limelight(package_path) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets())
    return manifest


def _files(folder: Path) -> dict[str, bytes]:
    return {str(item.relative_to(folder)): item.read_bytes() for item in sorted(folder.rglob("*")) if item.is_file()}


# --- round trips ------------------------------------------------------------


@pytest.mark.parametrize("name", ["sine.pfigf", "sine.pfig"])
def test_a_small_figure_round_trips_into_a_project(tmp_path: Path, name: str) -> None:
    package = _small_figure().write_pfig(tmp_path / name)

    direct = LimelightProject(title="report", authors=["Test"])
    direct_spec = direct.add_figure(_small_figure())
    via_package = _project(package)

    (packaged_spec,) = via_package.figures
    assert [panel.lines for panel in packaged_spec.panels] == [panel.lines for panel in direct_spec.panels]
    assert [dataset.data_sha256 for dataset in via_package.datasets] == [d.data_sha256 for d in direct.datasets]
    assert packaged_spec.panels[0].x_axis.share_group == "sine-share-1"
    manifest = _manifest(via_package.write(tmp_path / "report.llf"))
    assert [figure["id"] for figure in manifest["figures"]] == ["sine"]
    with open_limelight(via_package.write(tmp_path / "report.limelight")) as archive:
        assert archive.manifest_json()["figures"][0]["id"] == "sine"


@pytest.mark.parametrize("name", ["big.pfigf", "big.pfig"])
def test_a_large_series_figure_round_trips_with_its_hdf5(tmp_path: Path, name: str) -> None:
    package = _large_figure().write_pfig(tmp_path / name)
    project = _project(package)
    (source,) = project.datasets
    report = project.write(tmp_path / "report.llf")
    manifest = _manifest(report)
    assert manifest["datasets"] == [f"datasets/{source.id}.ssrec"]
    with open_limelight(report) as opened:
        [spec] = opened.datasets().values()
    assert len(source["y"]) == mpl_capture.LARGE_SERIES_POINTS
    assert spec.identity() == source.spec.identity()


def test_hdf5_is_stored_uncompressed_in_a_zip(tmp_path: Path) -> None:
    package = _large_figure().write_pfig(tmp_path / "big.pfig")
    with zipfile.ZipFile(package) as archive:
        kinds = {info.filename: info.compress_type for info in archive.infolist()}
    assert any(name.endswith(".h5") for name in kinds)
    for name, kind in kinds.items():
        assert kind == (zipfile.ZIP_STORED if name.endswith(".h5") else zipfile.ZIP_DEFLATED)


def test_views_travel_with_their_figure(tmp_path: Path) -> None:
    fig = _small_figure()
    views = [
        fig.view(id="early").xlim(0.0, 2.0),
        fig.view(id="late").xlim(8.0, 10.0).vspan(8.5, 9.0, label="burst"),
        FigureView(id="whole", ref="sine"),
    ]
    package = fig.write_pfig(tmp_path / "sine.pfigf", views=views)
    project = _project(package)
    assert [view.id for view in project.figure_views] == ["early", "late", "whole"]
    project.set_story_markdown("# R\n\n@figure(early)\n\n@figure(late)\n", base_dir=tmp_path)
    manifest = _manifest(project.write(tmp_path / "report.llf"))
    actions = {view["id"]: view["actions"] for view in manifest["figureViews"]}
    assert len(actions["late"]) == 2 and actions["whole"] == []


def test_a_view_needs_an_id_and_must_be_of_the_figure(tmp_path: Path) -> None:
    fig = _small_figure()
    with pytest.raises(ValueError, match="needs an id"):
        fig.write_pfig(tmp_path / "a.pfigf", views=[fig.view().xlim(0, 1)])
    with pytest.raises(ValueError, match="not of 'sine'"):
        fig.write_pfig(tmp_path / "b.pfigf", views=[FigureView(id="v", ref="other")])


# --- the same figure, the same bytes ----------------------------------------


@pytest.mark.parametrize("suffix", [".pfigf", ".pfig"])
def test_the_same_figure_writes_the_same_bytes(tmp_path: Path, suffix: str) -> None:
    first = _small_figure().write_pfig(tmp_path / f"a{suffix}")
    second = _small_figure().write_pfig(tmp_path / f"b{suffix}")
    if suffix == ".pfig":
        assert first.read_bytes() == second.read_bytes()
    else:
        assert _files(first) == _files(second)
        assert set(_files(first)) == {
            "manifest.json", "spec.json", "preview.png", "datasets/sine-data.csv", "datasets/sine-data.ssrec",
        }


def test_the_preview_has_no_matplotlib_metadata(tmp_path: Path) -> None:
    preview = (_small_figure().write_pfig(tmp_path / "a.pfigf") / "preview.png").read_bytes()
    assert preview.startswith(b"\x89PNG")
    assert b"matplotlib" not in preview.lower() and b"Software" not in preview


def test_the_preview_follows_the_context(tmp_path: Path) -> None:
    from PIL import Image

    def size(context: FigureContext | None, name: str) -> tuple[int, int]:
        package = _small_figure().write_pfig(tmp_path / name, context=context)
        with Image.open(package / "preview.png") as image:
            return image.size

    default = size(None, "default.pfigf")
    # A4 with 15mm margins: a 180mm column at 150dpi.
    assert abs(default[0] - 180 / 25.4 * 150) <= 1
    narrow = size(FigureContext(page=PageGeometry.paged(width_mm=110.0, margin_lr_mm=15.0), preview_dpi=100), "n.pfigf")
    assert abs(narrow[0] - 80 / 25.4 * 100) <= 1


def test_the_watermark_can_be_turned_off(tmp_path: Path) -> None:
    stamped = _small_figure().write_pfig(tmp_path / "a.pfigf") / "preview.png"
    clean = _small_figure().write_pfig(tmp_path / "b.pfigf", context=FigureContext(draft_watermark=False)) / "preview.png"
    assert stamped.read_bytes() != clean.read_bytes()


def test_writing_a_package_leaves_the_scripts_figure_as_it_was(tmp_path: Path) -> None:
    fig = _small_figure()
    size = tuple(fig.mpl_figure.get_size_inches())
    texts = len(fig.mpl_figure.texts)
    fig.write_pfig(tmp_path / "a.pfigf")
    assert tuple(fig.mpl_figure.get_size_inches()) == size
    assert len(fig.mpl_figure.texts) == texts


def test_the_preview_is_not_carried_into_the_project(tmp_path: Path) -> None:
    report = _project(_small_figure().write_pfig(tmp_path / "a.pfigf")).write(tmp_path / "report.llf")
    assert not any(item.name == "preview.png" for item in report.rglob("*"))


# --- names and overwriting --------------------------------------------------


def test_a_figure_package_has_a_figure_package_name(tmp_path: Path) -> None:
    with pytest.raises(FigurePackageError, match="a figure package is named"):
        _small_figure().write_pfig(tmp_path / "sine.png")


def test_an_existing_package_is_replaced_only_when_asked(tmp_path: Path) -> None:
    _small_figure().write_pfig(tmp_path / "a.pfigf")
    with pytest.raises(FileExistsError):
        _small_figure().write_pfig(tmp_path / "a.pfigf")
    _small_figure().write_pfig(tmp_path / "a.pfigf", overwrite=True)
    assert [item.name for item in tmp_path.iterdir() if item.name.startswith(".")] == []


def test_ids_already_in_the_project_are_refused(tmp_path: Path) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    project = _project(package)
    with pytest.raises(ValueError, match="already has a figure 'sine'"):
        project.add_figure_package(package)
    other = _small_figure("other").configure(dataset_id="sine-data").write_pfig(tmp_path / "b.pfigf")
    with pytest.raises(ValueError, match="already has a dataset 'sine-data'"):
        project.add_figure_package(other)


def test_a_packaged_dataset_cannot_be_extended(tmp_path: Path) -> None:
    project = _project(_small_figure().write_pfig(tmp_path / "a.pfigf"))
    fig, ax = mpl_capture.subplots()
    ax.plot(np.arange(50.0), np.arange(50.0) ** 2)
    with pytest.raises(ValueError, match="cannot add to it"):
        project.add_figure(fig.configure(id="square", title="Square", dataset_id="sine-data"))


# --- data outside the package -------------------------------------------------


def _ssrec_of(package: Path, dataset_id: str) -> Path:
    return package / "datasets" / f"{dataset_id}.ssrec"


def test_a_folder_package_names_a_scripts_file_where_it_is(tmp_path: Path) -> None:
    data = _h5(tmp_path / "data" / "rec.h5")
    package = _local_figure(str(data)).write_pfig(tmp_path / "_build" / "figures" / "rec.pfigf")
    manifest = json.loads((package / "manifest.json").read_text())
    assert [entry["id"] for entry in manifest["datasets"]] == ["rec-src"]
    [file] = ss.load(_ssrec_of(package, "rec-src")).files()
    # Relative to the .ssrec (4.1), and loaded with confine="checked".
    assert Path(file).resolve() == data.resolve()
    assert read_figure_package(package).datasets[0].id == "rec-src"


def test_a_pfig_zip_copies_the_data_in(tmp_path: Path) -> None:
    data = _h5(tmp_path / "data" / "rec.h5")
    package = _local_figure(str(data)).write_pfig(tmp_path / "rec.pfig")
    data.unlink()
    report = _project(package).write(tmp_path / "report.limelight")
    manifest = _manifest(report)
    assert "datasets/rec-src.ssrec" in manifest["datasets"]
    with zipfile.ZipFile(report) as archive:
        assert "datasets/rec-src.h5" in archive.namelist()


def test_a_zip_naming_a_file_outside_it_is_refused(tmp_path: Path) -> None:
    data = _h5(tmp_path / "data" / "rec.h5")
    folder = _local_figure(str(data)).write_pfig(tmp_path / "rec.pfigf")
    archive = tmp_path / "rec.pfig"
    with zipfile.ZipFile(archive, "w") as handle:
        for item in sorted(folder.rglob("*")):
            if item.is_file():
                handle.write(item, item.relative_to(folder).as_posix())
    with pytest.raises(FigurePackageError, match="outside|confine|leads out|not within"):
        read_figure_package(archive)


def test_a_report_of_folder_figures_bundles_into_one_that_holds_its_data(tmp_path: Path) -> None:
    _h5(tmp_path / "data" / "a.h5")
    _h5(tmp_path / "data" / "b.h5", offset=1.0)
    figures = tmp_path / "_build" / "figures"
    packages = [
        _local_figure(str(tmp_path / "data" / "a.h5"), "a").write_pfig(figures / "a.pfigf"),
        _local_figure(str(tmp_path / "data" / "b.h5"), "b").write_pfig(figures / "b.pfigf"),
    ]
    report = _project(*packages).write(tmp_path / "_build" / "report.llf")
    bundled = bundle(report)
    assert bundled.suffix == ".limelight"
    assert cli.main(["verify", str(bundled)]) == 0
    with zipfile.ZipFile(bundled) as archive:
        names = archive.namelist()
    assert "datasets/a-src.h5" in names and "datasets/b-src.h5" in names


def test_changed_data_fails_verify(tmp_path: Path) -> None:
    data = _h5(tmp_path / "data" / "rec.h5")
    report = _project(_local_figure(str(data)).write_pfig(tmp_path / "rec.pfigf")).write(tmp_path / "report.llf")
    pyplot.close("all")  # the preview's series holds the file open
    gc.collect()
    with h5py.File(data, "r+") as handle:
        handle["/v"][3] = -1.0
    assert cli.main(["verify", str(report)]) != 0


def test_a_version_1_package_is_refused_with_rebuild(tmp_path: Path) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    _rewrite(package, "manifest.json", lambda data: data.update(formatVersion=1))
    with pytest.raises(FigurePackageError, match="rebuild"):
        read_figure_package(package)


def test_the_manifest_gives_each_datasets_full_data_sha256(tmp_path: Path) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    manifest = json.loads((package / "manifest.json").read_text())
    [entry] = manifest["datasets"]
    assert len(entry["dataSha256"]) == 64 and "dataSha256" not in manifest
    assert entry["dataSha256"] == read_figure_package(package).datasets[0].data_sha256


# --- a package from somewhere else ------------------------------------------


def _rewrite(package: Path, name: str, change) -> None:
    path = package / name
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def test_a_changed_data_file_is_refused_when_read(tmp_path: Path) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    csv_file = package / "datasets" / "sine-data.csv"
    csv_file.write_bytes(csv_file.read_bytes().replace(b"0", b"1", 1))
    [dataset] = read_figure_package(package).datasets
    with pytest.raises(ss.SourceChangedError):
        dataset.spec.verify()


def test_a_changed_data_file_in_a_zip_is_refused_when_read(tmp_path: Path) -> None:
    folder = _large_figure().write_pfig(tmp_path / "big.pfigf")
    (h5,) = folder.glob("datasets/*.h5")
    pyplot.close("all")
    gc.collect()
    with h5py.File(h5, "r+") as handle:
        [name] = [f"{group}/y" for group in handle if isinstance(handle[group], h5py.Group)]
        handle[name][0] = 42.0
    archive = tmp_path / "big.pfig"
    with zipfile.ZipFile(archive, "w") as handle:
        for item in sorted(folder.rglob("*")):
            if item.is_file():
                handle.write(item, item.relative_to(folder).as_posix())
    [dataset] = read_figure_package(archive).datasets
    with pytest.raises(ss.SourceChangedError):
        dataset.spec.verify()


@pytest.mark.parametrize("path", ["../outside.csv", "/etc/passwd", "data/../../x.csv", "C:/x.csv", "data\\x.csv"])
def test_a_member_path_that_leaves_the_package_is_refused(tmp_path: Path, path: str) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    _rewrite(package, "manifest.json", lambda data: data["datasets"][0].update(id=path))
    with pytest.raises(FigurePackageError):
        read_figure_package(package)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_symlink_out_of_the_folder_is_refused(tmp_path: Path) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    csv_file = package / "datasets" / "sine-data.csv"
    outside = tmp_path / "outside.csv"
    shutil.move(csv_file, outside)
    csv_file.symlink_to(outside)
    archive = tmp_path / "a.pfig"
    with zipfile.ZipFile(archive, "w") as handle:
        for item in sorted(package.rglob("*")):
            if item.is_file() or item.is_symlink():
                handle.write(item, item.relative_to(package).as_posix())
    # A zip holds the file's bytes, not the link; a folder is read with
    # confine="checked", which allows a checked file outside it.
    assert read_figure_package(archive).datasets[0].id == "sine-data"
    ssrec = package / "datasets" / "sine-data.ssrec"
    ssrec.unlink()
    ssrec.symlink_to(outside)
    with pytest.raises(FigurePackageError):
        read_figure_package(package)


def test_a_class_outside_the_writers_is_refused(tmp_path: Path) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    _rewrite(package, "spec.json", lambda data: data["views"].append({"type": "Path", "fields": {}}))
    with pytest.raises(FigurePackageError, match="names a class it may not: 'Path'"):
        read_figure_package(package)


def test_a_field_a_class_does_not_have_is_refused(tmp_path: Path) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    _rewrite(package, "spec.json", lambda data: data["figure"]["fields"].update(sneaky=1))
    with pytest.raises(FigurePackageError, match="fields it does not have"):
        read_figure_package(package)


@pytest.mark.parametrize("fragment", ["./secret.dhall", "/etc/limelight.dhall", "~/x.dhall", "env:HOME"])
def test_dhall_that_imports_is_refused(tmp_path: Path, fragment: str) -> None:
    fig = _small_figure()
    package = fig.write_pfig(tmp_path / "a.pfigf", views=[FigureView(id="v", ref="sine", actions=[])])
    _rewrite(package, "spec.json", lambda data: data["views"][0]["fields"]["actions"].append(fragment))
    with pytest.raises(FigurePackageError, match="import"):
        read_figure_package(package)


def test_a_newer_format_is_refused(tmp_path: Path) -> None:
    package = _small_figure().write_pfig(tmp_path / "a.pfigf")
    _rewrite(package, "manifest.json", lambda data: data.update(formatVersion=3))
    with pytest.raises(FigurePackageError, match="format version 3"):
        read_figure_package(package)


def test_the_encoding_keeps_tuples_dicts_and_classes() -> None:
    fig = _small_figure()
    project = LimelightProject(title="t", authors=["Test"])
    spec = project.add_figure(fig)
    assert decode(json.loads(json.dumps(encode(spec)))) == spec
    assert decode(encode({"a": (1, 2.5, None)})) == {"a": (1, 2.5, None)}


def test_the_encoding_refuses_what_it_cannot_write() -> None:
    with pytest.raises(FigurePackageError, match="cannot write a PosixPath|cannot write a WindowsPath"):
        encode(Path(os.getcwd()))


def test_a_packaged_dataset_keeps_its_column_order(tmp_path: Path) -> None:
    fig, ax = mpl_capture.subplots()
    x = np.linspace(0.0, 1.0, 5)
    ax.plot(x, x * 3.0, name="zeta", x_name="time")
    ax.plot(x, x * 2.0, name="alpha", x_name="time")
    fig.configure(id="ordered", title="Ordered")
    direct = LimelightProject(title="report", authors=["Test"])
    direct.add_figure(fig)
    project = _project(fig.write_pfig(tmp_path / "ordered.pfigf"))
    assert [dataset.columns for dataset in project.datasets] == [d.columns for d in direct.datasets]
    assert project.datasets[0].columns == ["time", "zeta", "alpha"]


def test_a_list_caption_travels_in_the_figure_package(tmp_path: Path) -> None:
    from limelight import LimelightProject, mpl_subplots

    fig, ax = mpl_subplots()
    ax.plot([0.0, 1.0], [1.0, 3.0])
    fig.configure(id="line", title="Line", caption="A long caption", list_caption="Short")
    project = LimelightProject(title="t", authors=["tests"])
    project.add_figure_package(fig.write_pfig(tmp_path / "line.pfig"))

    assert [(spec.caption, spec.list_caption) for spec in project.figures] == [("A long caption", "Short")]
