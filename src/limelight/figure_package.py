"""Figure packages: one figure, compiled, in a file of its own (`.pfig`, `.pfigf`, `.pfigf.local`).

A figure package is what lets each figure of a report be its own build step
(doc/design/incremental-building.md, "The figure package"). A figure script
captures its figure and writes it with `CapturingFigure.write_pfig`; the
report's build adds it with `LimelightProject.add_figure_package`, which
needs neither matplotlib nor the script, and reads only the small parts of
the package until the project is written.

Like a project, a figure package comes as a zip (`.pfig`), a folder
(`.pfigf`), or a folder that may name HDF5 files on this computer rather
than hold them (`.pfigf.local`). It holds:

- `manifest.json`: the format and its version, the figure's id, each data
  file the package holds with its SHA-256 and size, each local file it names
  with its path, SHA-256 and size, and `dataSha256Prefix8`, a digest of all
  of those, which changes whenever the figure's data does;
- `spec.json`: the figure, the views that come with it, and the definitions
  of its datasets. Each object is written with the name of its class, and
  only the writer's own data classes are read back;
- the data, at each dataset's `path`: the CSV as the writer encoded it, and
  the HDF5 files verbatim (stored, not compressed, in a zip);
- `preview.png`: the figure as matplotlib drew it, to look at without
  opening Limelight - stamped DRAFT unless the `FigureContext` says not to.
  It is never carried into a project.

A package may come from somewhere else, so reading one checks it as it would
a project: every file's size and SHA-256, every member path stays inside the
package, local files only in a folder opened as `.pfigf.local` and under the
local-path rules (local_files), and no Dhall fragment in the spec may import
anything, since the spec's actions and indexes are spliced into the
project's manifest.

Writing the same figure twice writes the same bytes: JSON with sorted keys,
zip entries in order with a fixed time, and a preview without matplotlib's
metadata.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePath, PurePosixPath
from typing import Any, Iterator, Sequence

import numpy as np

from . import writer as _writer
from .local_files import (
    LocalFile,
    LocalFileError,
    checked_local_file,
    file_sha256,
    is_network_path,
    manifest_path,
    require_regular_file,
)
from .reader import LimelightError
from .signing import DocumentSignature
from .writer import Dataset, FigureContext, FigureSpec, FigureView, FigureViewBuilder, HdfDataset

FORMAT = "limelight-figure-package"
FORMAT_VERSION = 1
ZIP_SUFFIX = ".pfig"
FOLDER_SUFFIX = ".pfigf"
LOCAL_FOLDER_SUFFIX = ".pfigf.local"
SUFFIXES = (LOCAL_FOLDER_SUFFIX, FOLDER_SUFFIX, ZIP_SUFFIX)
MANIFEST = "manifest.json"
SPEC = "spec.json"
PREVIEW = "preview.png"
_RESERVED = {MANIFEST, SPEC, PREVIEW}
# A fixed time for every zip entry, so the same figure zips to the same bytes.
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
_CHUNK_BYTES = 1 << 20
# The share groups mpl_capture names for itself, numbered from a counter for
# the whole process; a name the script gave is none of these.
_AUTOMATIC_SHARE_GROUP = re.compile(r"(?:panel-\d+-\d+-\d+|share-[xy]-\d+(?:-(?:col|row)\d+)?)")


class FigurePackageError(LimelightError):
    """A figure package cannot be written, or is not one that can be read."""


@dataclass
class FigurePackage:
    """A figure package as read: what `add_figure_package` registers."""

    path: Path
    figure: FigureSpec
    views: list[FigureView]
    datasets: list[Dataset]
    hdf_datasets: list[HdfDataset]
    data_sha256_prefix8: str


# --- the spec's encoding ----------------------------------------------------


def _allowed_classes() -> dict[str, type]:
    """The classes spec.json may name: the writer's data classes, and signatures."""
    classes = {
        name: value
        for name, value in vars(_writer).items()
        if isinstance(value, type) and dataclasses.is_dataclass(value) and value.__module__ == _writer.__name__
    }
    classes["DocumentSignature"] = DocumentSignature
    return classes


def encode(value: Any) -> Any:
    """`value` as JSON data, each object tagged with its class's name."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, np.generic):
        return encode(value.item())
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, tuple):
        return {"tuple": [encode(item) for item in value]}
    if isinstance(value, list):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise FigurePackageError(f"cannot encode a dict with keys that are not text: {sorted(map(repr, value))}")
        return {"dict": {key: encode(item) for key, item in value.items()}}
    cls = type(value)
    if dataclasses.is_dataclass(value) and _allowed_classes().get(cls.__name__) is cls:
        return {
            "type": cls.__name__,
            "fields": {item.name: encode(getattr(value, item.name)) for item in dataclasses.fields(value) if item.init},
        }
    raise FigurePackageError(f"cannot write a {cls.__name__} into a figure package")


def decode(data: Any, classes: dict[str, type] | None = None) -> Any:
    """The value `encode` wrote. Only the allowed classes are made, and only from their own fields."""
    classes = classes if classes is not None else _allowed_classes()
    if data is None or isinstance(data, (bool, str, int, float)):
        return data
    if isinstance(data, list):
        return [decode(item, classes) for item in data]
    if not isinstance(data, dict):
        raise FigurePackageError(f"spec.json holds a value of an unknown kind: {type(data).__name__}")
    if set(data) == {"tuple"} and isinstance(data["tuple"], list):
        return tuple(decode(item, classes) for item in data["tuple"])
    if set(data) == {"dict"} and isinstance(data["dict"], dict):
        return {str(key): decode(item, classes) for key, item in data["dict"].items()}
    if set(data) == {"type", "fields"} and isinstance(data["fields"], dict):
        cls = classes.get(data["type"]) if isinstance(data["type"], str) else None
        if cls is None:
            raise FigurePackageError(f"spec.json names a class it may not: {data['type']!r}")
        known = {item.name for item in dataclasses.fields(cls) if item.init}
        unknown = set(data["fields"]) - known
        if unknown:
            raise FigurePackageError(f"spec.json gives {cls.__name__} fields it does not have: {sorted(unknown)}")
        try:
            return cls(**{name: decode(item, classes) for name, item in data["fields"].items()})
        except (TypeError, ValueError) as error:
            raise FigurePackageError(f"spec.json holds a {cls.__name__} that cannot be made: {error}") from None
    raise FigurePackageError(f"spec.json holds an object of an unknown shape: keys {sorted(data)}")


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def _data_digest(files: Sequence[dict[str, Any]], local_files: Sequence[dict[str, Any]]) -> str:
    """The first eight hex digits of one digest over every data file, held or named."""
    parts = sorted(f"{entry['path']}\0{entry['sha256']}\0{entry['sizeBytes']}" for entry in [*files, *local_files])
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:8]


def _check_member_name(name: Any, what: str) -> str:
    """A path inside a package: relative, forward slashes, nothing that climbs out."""
    if not isinstance(name, str) or not name:
        raise FigurePackageError(f"{what}: a path inside the package must be text")
    pure = PurePosixPath(name)
    if (
        "\\" in name
        or ":" in name
        or pure.is_absolute()
        or any(part in ("", ".", "..") for part in name.split("/"))
        or name in _RESERVED
    ):
        raise FigurePackageError(f"{what}: {name!r} is not a path inside the package")
    return name


# --- writing ----------------------------------------------------------------


def package_kind(path: str | os.PathLike[str]) -> str:
    """"zip", "folder" or "local" from a figure package's name; FigurePackageError for any other name."""
    name = PurePath(path).name
    if name.endswith(LOCAL_FOLDER_SUFFIX):
        return "local"
    if name.endswith(FOLDER_SUFFIX):
        return "folder"
    if name.endswith(ZIP_SUFFIX):
        return "zip"
    raise FigurePackageError(f"{name}: a figure package is named *{ZIP_SUFFIX}, *{FOLDER_SUFFIX} or *{LOCAL_FOLDER_SUFFIX}")


def _as_view(view: FigureView | FigureViewBuilder, figure_id: str) -> FigureView:
    if isinstance(view, FigureViewBuilder):
        view = FigureView(id=view.id, ref=view.figure_id, actions=list(view.actions))
    if not isinstance(view, FigureView):
        raise TypeError(f"a figure package's views are FigureViews or fig.view() builders, not {type(view).__name__}")
    if view.id is None:
        raise ValueError("a view written into a figure package needs an id, to be named in the story: view(id=...)")
    if view.ref != figure_id:
        raise ValueError(f"view {view.id!r} is of figure {view.ref!r}, not of {figure_id!r}")
    return view


def _stable_share_groups(figure_spec: FigureSpec) -> FigureSpec:
    """The figure with mpl_capture's automatic share-group names made `<figure id>-share-<n>`.

    Those names come from a counter for the whole process, so the same figure
    built after another would otherwise write different bytes; named after
    the figure, they cannot meet another figure's groups either.
    """
    renamed: dict[str, str] = {}

    def stable(axis: Any) -> Any:
        if axis is None or axis.share_group is None or not _AUTOMATIC_SHARE_GROUP.fullmatch(axis.share_group):
            return axis
        name = renamed.setdefault(axis.share_group, f"{figure_spec.id}-share-{len(renamed) + 1}")
        return dataclasses.replace(axis, share_group=name)

    panels = [
        dataclasses.replace(panel, x_axis=stable(panel.x_axis), y_axis=stable(panel.y_axis)) for panel in figure_spec.panels
    ]
    return dataclasses.replace(figure_spec, panels=panels)


def write_figure_package(
    figure: Any,
    path: str | os.PathLike[str],
    *,
    context: FigureContext | None = None,
    views: Sequence[FigureView | FigureViewBuilder] = (),
    overwrite: bool = False,
) -> Path:
    """Write the `CapturingFigure` `figure` as the figure package `path`; return `path`.

    See `CapturingFigure.write_pfig`.
    """

    target = Path(path)
    kind = package_kind(target)
    context = context if context is not None else FigureContext.default()
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")

    # Captured as add_figure captures it, into a project of its own that is
    # never written: what it registers is what the package holds.
    scratch = _writer.LimelightProject(title="figure package", authors=["figure package"])
    figure_spec = _stable_share_groups(figure.add_to(scratch))
    package_views = [_as_view(view, figure_spec.id) for view in views]
    seen_view_ids = set()
    for view in package_views:
        if view.id in seen_view_ids:
            raise ValueError(f"two views are both called {view.id!r}")
        seen_view_ids.add(view.id)

    local_sources = [source for source in scratch.hdf_datasets if source.local_path is not None]
    if local_sources and kind == "folder":
        raise ValueError(
            f"{target.name}: the figure's data references local files ({', '.join(s.id for s in local_sources)}), "
            f"so write it as a *{LOCAL_FOLDER_SUFFIX} folder, or as a *{ZIP_SUFFIX} zip to copy them in"
        )
    keep_local = kind == "local"
    package_folder = Path(os.path.abspath(target.parent))

    members: dict[str, Path | bytes] = {}
    files: list[dict[str, Any]] = []
    local_files: list[dict[str, Any]] = []

    def hold(name: str, data: Path | bytes, what: str) -> None:
        _check_member_name(name, what)
        if name in members:
            raise FigurePackageError(f"{what}: two data files are both at {name!r}")
        members[name] = data
        if isinstance(data, bytes):
            digest, size = hashlib.sha256(data).hexdigest(), len(data)
        else:
            digest, size = file_sha256(data), data.stat().st_size
        files.append({"path": name, "sha256": digest, "sizeBytes": size})

    spec_datasets = []
    for dataset in scratch.datasets:
        hold(dataset.path, dataset.csv_bytes(), f"dataset {dataset.id!r}")
        schema_only = {name: dataclasses.replace(spec, values=[]) for name, spec in dataset.arrays.items()}
        spec_datasets.append(dataclasses.replace(dataset, arrays=schema_only, csv_data=None))

    spec_hdf = []
    for source in scratch.hdf_datasets:
        stripped = dataclasses.replace(source, hdf5_source_path=None, local_path=None, local_path_relative=False)
        if source.local_path is not None:
            source.check_local_file_unchanged()
            if keep_local:
                local_files.append(
                    {
                        "source": source.id,
                        "path": manifest_path(
                            source.local_path, given_relative=source.local_path_relative, package_folder=package_folder
                        ),
                        "sha256": source.sha256,
                        "sizeBytes": source.size_bytes,
                    }
                )
            else:
                # Copied in, it is held like any bundled file.
                hold(source.path, source.local_path, f"hdf dataset {source.id!r}")
                stripped = dataclasses.replace(stripped, sha256=None, size_bytes=None)
        elif source.url is None:
            assert source.hdf5_source_path is not None
            hold(source.path, Path(source.hdf5_source_path), f"hdf dataset {source.id!r}")
        spec_hdf.append(stripped)

    spec = {
        "figure": encode(figure_spec),
        "views": encode(package_views),
        "datasets": encode(spec_datasets),
        "hdfDatasets": encode(spec_hdf),
    }
    manifest = {
        "format": FORMAT,
        "formatVersion": FORMAT_VERSION,
        "figureId": figure_spec.id,
        "dataSha256Prefix8": _data_digest(files, local_files),
        "files": sorted(files, key=lambda entry: entry["path"]),
        "localFiles": sorted(local_files, key=lambda entry: entry["source"]),
        "preview": PREVIEW,
    }
    members[MANIFEST] = _json_bytes(manifest)
    members[SPEC] = _json_bytes(spec)
    members[PREVIEW] = render_preview(figure.mpl_figure, figure_spec, context)

    _replace_with(target, members, as_zip=kind == "zip", overwrite=overwrite)
    return target


def _replace_with(target: Path, members: dict[str, Path | bytes], *, as_zip: bool, overwrite: bool) -> None:
    """Write `members` to a sibling of `target`, then put it in `target`'s place."""
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
    try:
        if as_zip:
            staged = staging / target.name
            _write_zip(staged, members)
        else:
            staged = staging / "package"
            for name, data in members.items():
                destination = staged / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(data, bytes):
                    destination.write_bytes(data)
                else:
                    shutil.copyfile(data, destination)
        if target.exists() or target.is_symlink():
            if not overwrite:
                raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:
                target.unlink()
        os.replace(staged, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _write_zip(path: Path, members: dict[str, Path | bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name in sorted(members):
            data = members[name]
            info = zipfile.ZipInfo(name, date_time=_ZIP_TIME)
            info.external_attr = 0o644 << 16
            # HDF5 is dense already: compressing it again costs time and saves nothing.
            info.compress_type = zipfile.ZIP_STORED if name.endswith((".h5", ".hdf5")) else zipfile.ZIP_DEFLATED
            if isinstance(data, bytes):
                archive.writestr(info, data)
            else:
                info.file_size = data.stat().st_size
                with open(data, "rb") as source, archive.open(info, "w", force_zip64=True) as sink:
                    shutil.copyfileobj(source, sink, _CHUNK_BYTES)


# --- the preview ------------------------------------------------------------


def _preview_size_inches(mpl_figure: Any, figure_spec: FigureSpec, context: FigureContext) -> tuple[float, float]:
    """The figure as wide as it will be in the column, in the proportions the story gives it.

    A page of no fixed width (`PageGeometry.fluid()`) keeps the matplotlib
    figure's own width.
    """
    width_in, height_in = (float(value) for value in mpl_figure.get_size_inches())
    size = figure_spec.size
    aspect = size.aspect if size is not None and size.aspect is not None else height_in / width_in
    page = context.page
    if page.width_mm is not None:
        column_mm = page.width_mm - 2 * page.margin_lr_mm
        width = size.width if size is not None else None
        if width is not None and width.millimetres_value is not None:
            width_mm = min(column_mm, width.millimetres_value)
        elif width is not None and width.percent_value is not None:
            width_mm = column_mm * width.percent_value / 100.0
        else:
            width_mm = column_mm
        width_in = width_mm / 25.4
    return width_in, width_in * aspect


def _apply_typography(mpl_figure: Any, context: FigureContext) -> None:
    from .typography import FigureText, register_fonts_with_matplotlib, resolve_fonts

    fonts = resolve_fonts({"story": {}}, None)
    register_fonts_with_matplotlib(fonts, context.typography)
    text = FigureText.from_typography(context.typography, fonts)
    for axes in mpl_figure.axes:
        axes.title.set_fontproperties(text.title)
        axes.xaxis.label.set_fontproperties(text.axis_label)
        axes.yaxis.label.set_fontproperties(text.axis_label)
        text.style_ticks(axes)
        legend = axes.get_legend()
        if legend is not None:
            for label in legend.get_texts():
                label.set_fontproperties(text.legend)


def _copy_figure(mpl_figure: Any) -> Any | None:
    """A copy of the figure to restyle for the preview, leaving the script's own alone; None if it cannot be copied."""
    import pickle

    try:
        return pickle.loads(pickle.dumps(mpl_figure))
    except Exception:  # noqa: BLE001 - anything unpicklable just means drawing the original instead
        return None


def render_preview(mpl_figure: Any, figure_spec: FigureSpec, context: FigureContext) -> bytes:
    """The PNG preview: the figure at the column's width, in the context's typography and dpi.

    It is drawn on a copy, so the script's figure is as it was. A figure
    that cannot be copied is drawn as it is (sized for the column, stamped,
    then put back), without the typography.
    """
    from matplotlib import pyplot
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    copy = _copy_figure(mpl_figure)
    drawn = copy if copy is not None else mpl_figure
    original_size = drawn.get_size_inches().copy()
    original_canvas = drawn.canvas
    stamp = None
    try:
        width_in, height_in = _preview_size_inches(mpl_figure, figure_spec, context)
        drawn.set_size_inches(width_in, height_in)
        if copy is not None:
            _apply_typography(copy, context)
            # The document's type is not matplotlib's, so margins laid out
            # for matplotlib's would clip it; a layout the script chose stays.
            if copy.get_layout_engine() is None:
                copy.set_layout_engine("tight")
        if context.draft_watermark:
            stamp = drawn.text(
                0.5, 0.5, "DRAFT",
                transform=drawn.transFigure, ha="center", va="center", rotation=30,
                fontsize=max(12.0, width_in * 72.0 / 6.0), fontweight="bold",
                color="#808080", alpha=0.3, zorder=1000,
            )
        FigureCanvasAgg(drawn)
        output = io.BytesIO()
        # No Software entry: the same figure is the same bytes, whichever matplotlib drew it.
        drawn.savefig(output, format="png", dpi=context.preview_dpi, metadata={"Software": None})
        return output.getvalue()
    finally:
        if copy is not None:
            pyplot.close(copy)
        else:
            if stamp is not None:
                stamp.remove()
            drawn.set_size_inches(*original_size)
            drawn.set_canvas(original_canvas)


# --- reading ----------------------------------------------------------------


class _Container:
    """The members of a figure package, folder or zip, each checked as it is taken."""

    def __init__(self, path: Path) -> None:
        self.path = path
        if path.is_dir():
            self.root: Path | None = Path(os.path.realpath(path))
            self.archive: zipfile.ZipFile | None = None
        elif zipfile.is_zipfile(path):
            self.root = None
            self.archive = zipfile.ZipFile(path)
        else:
            raise FigurePackageError(f"{path}: not a figure package (neither a folder nor a zip)")

    def close(self) -> None:
        if self.archive is not None:
            self.archive.close()

    def _folder_member(self, name: str) -> Path:
        assert self.root is not None
        candidate = Path(os.path.realpath(self.root / name))
        if os.path.commonpath([candidate, self.root]) != str(self.root):
            raise FigurePackageError(f"{self.path}: {name!r} leads out of the package")
        require_regular_file(candidate, f"{self.path}: {name}")
        return candidate

    def read(self, name: str) -> bytes:
        try:
            if self.archive is not None:
                return self.archive.read(name)
            return self._folder_member(name).read_bytes()
        except (KeyError, LocalFileError):
            raise FigurePackageError(f"{self.path}: there is no {name} in the package") from None

    def verified_bytes(self, entry: dict[str, Any]) -> bytes:
        data = self.read(entry["path"])
        if len(data) != entry["sizeBytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise FigurePackageError(f"{self.path}: {entry['path']} is not the file the manifest gives")
        return data

    def verified_file(self, entry: dict[str, Any]) -> Path:
        """A held file as a path on disk: the folder's own file, or one taken out of the zip."""
        name = entry["path"]
        if self.archive is None:
            try:
                path = self._folder_member(name)
            except LocalFileError:
                raise FigurePackageError(f"{self.path}: there is no {name} in the package") from None
            if path.stat().st_size != entry["sizeBytes"] or file_sha256(path) != entry["sha256"]:
                raise FigurePackageError(f"{self.path}: {name} is not the file the manifest gives")
            return path
        return _extracted(self.archive, self.path, entry)


def _extracted(archive: zipfile.ZipFile, package_path: Path, entry: dict[str, Any]) -> Path:
    """A zip member in the cache, named by its digest, so it is taken out (and checked) once."""
    from .cachedir import resolve_cache_dir

    folder = resolve_cache_dir() / "figure-package-data"
    target = folder / f"{entry['sha256']}{PurePosixPath(entry['path']).suffix}"
    if target.is_file() and target.stat().st_size == entry["sizeBytes"]:
        return target
    folder.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=folder, prefix=".", suffix=".part")
    digest = hashlib.sha256()
    try:
        with os.fdopen(handle, "wb") as sink, archive.open(entry["path"]) as source:
            for chunk in iter(lambda: source.read(_CHUNK_BYTES), b""):
                digest.update(chunk)
                sink.write(chunk)
        if digest.hexdigest() != entry["sha256"] or os.path.getsize(name) != entry["sizeBytes"]:
            raise FigurePackageError(f"{package_path}: {entry['path']} is not the file the manifest gives")
        os.replace(name, target)
    except KeyError:
        raise FigurePackageError(f"{package_path}: there is no {entry['path']} in the package") from None
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return target


def _load_json(container: _Container, name: str) -> Any:
    try:
        return json.loads(container.read(name).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FigurePackageError(f"{container.path}: {name} is not JSON: {error}") from None


def _file_entries(manifest: dict[str, Any], key: str, path: Path) -> list[dict[str, Any]]:
    entries = manifest.get(key, [])
    if not isinstance(entries, list):
        raise FigurePackageError(f"{path}: manifest {key} is not a list")
    checked = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise FigurePackageError(f"{path}: manifest {key} holds something other than a file entry")
        sha256, size = entry.get("sha256"), entry.get("sizeBytes")
        if not (isinstance(sha256, str) and len(sha256) == 64 and all(c in "0123456789abcdef" for c in sha256)):
            raise FigurePackageError(f"{path}: manifest {key} gives a sha256 that is not one")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise FigurePackageError(f"{path}: manifest {key} gives a size that is not one")
        if not isinstance(entry.get("path"), str) or not entry["path"]:
            raise FigurePackageError(f"{path}: manifest {key} gives an entry with no path")
        checked.append(entry)
    return checked


def _check_no_imports(text: str, what: str) -> None:
    """Refuse Dhall that imports anything: a figure package's fragments are spliced into a project."""
    from .dhall_subset import DhallError, _Tokenizer

    try:
        tokens = _Tokenizer(text, what).tokens()
    except DhallError as error:
        raise FigurePackageError(f"{what} is not Dhall Limelight writes: {error}") from None
    imports = [token.text for token in tokens if token.kind == "import"]
    if imports:
        raise FigurePackageError(f"{what} imports {imports[0]!r}; a figure package may not import anything")


def _expect(value: Any, cls: type, what: str) -> Any:
    if not isinstance(value, cls):
        raise FigurePackageError(f"spec.json: {what} is not a {cls.__name__}")
    return value


def read_figure_package(path: str | os.PathLike[str]) -> FigurePackage:
    """The figure, views and datasets of the figure package at `path`, every file checked."""
    package_path = Path(path)
    container = _Container(package_path)
    try:
        return _read(package_path, container)
    finally:
        container.close()


def _read(package_path: Path, container: _Container) -> FigurePackage:
    manifest = _load_json(container, MANIFEST)
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise FigurePackageError(f"{package_path}: {MANIFEST} is not a figure package's")
    if manifest.get("formatVersion") != FORMAT_VERSION:
        raise FigurePackageError(
            f"{package_path}: figure package format version {manifest.get('formatVersion')!r}; "
            f"this Limelight reads version {FORMAT_VERSION}"
        )
    files = _file_entries(manifest, "files", package_path)
    local_entries = _file_entries(manifest, "localFiles", package_path)
    if manifest.get("dataSha256Prefix8") != _data_digest(files, local_entries):
        raise FigurePackageError(f"{package_path}: dataSha256Prefix8 does not match the files the manifest lists")
    files_by_path = {}
    for entry in files:
        _check_member_name(entry["path"], str(package_path))
        if entry["path"] in files_by_path:
            raise FigurePackageError(f"{package_path}: the manifest lists {entry['path']!r} twice")
        files_by_path[entry["path"]] = entry

    spec = _load_json(container, SPEC)
    if not isinstance(spec, dict):
        raise FigurePackageError(f"{package_path}: {SPEC} is not an object")
    classes = _allowed_classes()
    figure = _expect(decode(spec.get("figure"), classes), FigureSpec, "figure")
    views = [_expect(view, FigureView, "a view") for view in _expect(decode(spec.get("views", []), classes), list, "views")]
    datasets = [
        _expect(item, Dataset, "a dataset") for item in _expect(decode(spec.get("datasets", []), classes), list, "datasets")
    ]
    hdf_datasets = [
        _expect(item, HdfDataset, "an hdf dataset")
        for item in _expect(decode(spec.get("hdfDatasets", []), classes), list, "hdfDatasets")
    ]
    if manifest.get("figureId") != figure.id:
        raise FigurePackageError(f"{package_path}: the manifest and the spec name different figures")
    for view in views:
        if view.ref != figure.id or not isinstance(view.id, str):
            raise FigurePackageError(f"{package_path}: view {view.id!r} is not a named view of figure {figure.id!r}")
    ids = [item.id for item in [*datasets, *hdf_datasets]]
    if len(ids) != len(set(ids)):
        raise FigurePackageError(f"{package_path}: two datasets share an id")

    used: set[str] = set()

    def held(dataset_path: str, what: str) -> dict[str, Any]:
        _check_member_name(dataset_path, what)
        entry = files_by_path.get(dataset_path)
        if entry is None:
            raise FigurePackageError(f"{package_path}: {what}'s file {dataset_path!r} is not in the manifest")
        if dataset_path in used:
            raise FigurePackageError(f"{package_path}: two datasets are both at {dataset_path!r}")
        used.add(dataset_path)
        return entry

    loaded_datasets = []
    for dataset in datasets:
        if not isinstance(dataset.path, str) or dataset.csv_data is not None:
            raise FigurePackageError(f"{package_path}: dataset {dataset.id!r} is not one a figure package holds")
        entry = held(dataset.path, f"dataset {dataset.id!r}")
        loaded_datasets.append(dataclasses.replace(dataset, csv_data=container.verified_bytes(entry)))

    may_name_local = container.archive is None and package_path.name.endswith(LOCAL_FOLDER_SUFFIX)
    local_by_source = {}
    for entry in local_entries:
        if not may_name_local:
            raise FigurePackageError(
                f"{package_path} names a file on this computer ({entry['path']}), but it is not a "
                f"*{LOCAL_FOLDER_SUFFIX} folder; only a .local package may refer to local files, so it is corrupt"
            )
        local_by_source[entry.get("source")] = entry
    package_folder = Path(os.path.abspath(package_path)).parent

    loaded_hdf = []
    for source in hdf_datasets:
        what = f"hdf dataset {source.id!r}"
        if source.hdf5_source_path is not None or source.local_path is not None or source.local_path_relative:
            raise FigurePackageError(f"{package_path}: {what} names a file by a path of its own")
        local = local_by_source.pop(source.id, None)
        if local is not None:
            if source.url is not None:
                raise FigurePackageError(f"{package_path}: {what} is both remote and local")
            if is_network_path(local["path"]):
                raise LocalFileError(f"{what}: local path {local['path']!r} is a network path or URL; it was not opened")
            found = checked_local_file(
                LocalFile(path=local["path"], sha256=local["sha256"], size_bytes=local["sizeBytes"]),
                package_folder,
                f"{package_path}: {what}",
            )
            absolute = Path(os.path.abspath(found))
            loaded_hdf.append(
                dataclasses.replace(
                    source,
                    hdf5_source_path=absolute,
                    local_path=absolute,
                    local_path_relative=not Path(local["path"]).is_absolute(),
                    sha256=local["sha256"],
                    size_bytes=local["sizeBytes"],
                )
            )
        elif source.url is not None:
            if source.sha256 is None or source.size_bytes is None:
                raise FigurePackageError(f"{package_path}: remote {what} has no sha256 or size")
            loaded_hdf.append(source)
        else:
            entry = held(source.path, what)
            loaded_hdf.append(
                dataclasses.replace(source, hdf5_source_path=container.verified_file(entry), sha256=None, size_bytes=None)
            )
    if local_by_source:
        raise FigurePackageError(f"{package_path}: local files are named for sources it does not have")

    for text, what in _dhall_fragments(figure, views, loaded_datasets, loaded_hdf):
        _check_no_imports(text, f"{package_path}: {what}")

    return FigurePackage(
        path=package_path,
        figure=figure,
        views=views,
        datasets=loaded_datasets,
        hdf_datasets=loaded_hdf,
        data_sha256_prefix8=manifest["dataSha256Prefix8"],
    )


def _dhall_fragments(
    figure: FigureSpec, views: list[FigureView], datasets: list[Dataset], hdf_datasets: list[HdfDataset]
) -> Iterator[tuple[str, str]]:
    """Everything of the package that becomes Dhall in the project, as the project will render it."""
    try:
        yield figure.render(), f"figure {figure.id!r}"
        for view in views:
            yield view.render(), f"view {view.id!r}"
        for dataset in datasets:
            yield dataset.render_source(), f"dataset {dataset.id!r}"
        for source in hdf_datasets:
            # Its index is the one fragment not quoted; the rest is rendered from checked values.
            yield source.index.expr, f"hdf dataset {source.id!r}'s index"
            for spec in source.y_arrays:
                yield spec.render(), f"hdf dataset {source.id!r}'s array {spec.name!r}"
            for code in source.status_codes:
                yield code.render(), f"hdf dataset {source.id!r}'s status code {code.code!r}"
    except FigurePackageError:
        raise
    except Exception as error:  # noqa: BLE001 - a value the writer refuses to render is a bad package
        raise FigurePackageError(f"{figure.id!r}: the figure package holds a value Limelight cannot write: {error}") from None


def add_figure_package(project: Any, path: str | os.PathLike[str]) -> FigureSpec:
    """See `LimelightProject.add_figure_package`."""
    package = read_figure_package(path)
    if any(spec.id == package.figure.id for spec in project.figure_specs):
        raise ValueError(f"{path}: this project already has a figure {package.figure.id!r}")
    view_ids = {view.id for view in project.figure_views if view.id is not None}
    for view in package.views:
        if view.id in view_ids:
            raise ValueError(f"{path}: this project already has a figure view {view.id!r}")
    taken = {dataset.id for dataset in [*project.datasets, *project.hdf_datasets]}
    for dataset in [*package.datasets, *package.hdf_datasets]:
        if dataset.id in taken:
            raise ValueError(
                f"{path}: this project already has a dataset {dataset.id!r}. Two figure packages cannot "
                "share a dataset yet (doc/design/figure-package-dataset-dedupe.md): give each figure a "
                "dataset_id of its own"
            )
    taken_paths = {dataset.path for dataset in [*project.datasets, *project.hdf_datasets]}
    for dataset in [*package.datasets, *package.hdf_datasets]:
        if dataset.path in taken_paths:
            raise ValueError(f"{path}: this project already writes a file at {dataset.path!r}")

    project.datasets.extend(package.datasets)
    project.hdf_datasets.extend(package.hdf_datasets)
    project.figure_specs.append(package.figure)
    project.figure_views.extend(package.views)
    return package.figure


__all__ = [
    "FOLDER_SUFFIX",
    "FORMAT_VERSION",
    "FigurePackage",
    "FigurePackageError",
    "LOCAL_FOLDER_SUFFIX",
    "ZIP_SUFFIX",
    "add_figure_package",
    "package_kind",
    "read_figure_package",
    "render_preview",
    "write_figure_package",
]
