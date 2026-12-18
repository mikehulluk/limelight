"""Figure packages: one figure, compiled, in a file of its own (`.pfig`, `.pfigf`).

A figure package is what lets each figure of a report be its own build step
(doc/design/incremental-building.md, "The figure package"). A figure script
captures its figure and writes it with `CapturingFigure.write_pfig`; the
report's build adds it with `LimelightProject.add_figure_package`, which
needs neither matplotlib nor the script.

Like a project, a figure package comes as a zip (`.pfig`, self-contained)
or a folder (`.pfigf`, which may name data files outside it, as a build's
working folder holds them). It holds:

- `manifest.json`: the format and its version (2), the figure's id, each of
  its datasets (`datasets/<id>.ssrec`) with its `dataSha256` (seriessource's
  identity of its values), the datasets it plots from but does not hold
  (`datasetReferences`, which the report must add), and `dataSha256`, one
  digest of all of those, which changes whenever the figure's data does;
- `spec.json`: the figure, the views that come with it, and the control
  parameters it uses (which the report adds with it). Each object is
  written with the name of its class, and only the writer's own data
  classes are read back;
- each dataset as a seriessource recording, `datasets/<id>.ssrec` with its
  files beside it: every array with block checks, so its values are checked
  as they are read (no file is hashed whole);
- `preview.png`: the figure as matplotlib drew it, to look at without
  opening Limelight - stamped DRAFT unless the `FigureContext` says not to.
  It is never carried into a project.

A package may come from somewhere else, so reading one checks it as a
project is: a zip is extracted whole and its datasets may name only files
inside it (`confine=True`); a folder's may name checked files anywhere
(`confine="checked"`). No Dhall fragment in the spec may import anything,
since the spec's actions are spliced into the project's manifest. A package
of version 1 is refused: rebuild it.

Writing the same figure twice writes the same bytes: JSON with sorted keys,
zip entries in order with a fixed time, and a preview without matplotlib's
metadata.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import io
import os
import re
import shutil
import tempfile
import warnings
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any, Iterator, Sequence

from . import package_io as _io
from . import writer as _writer
from .datasets import Dataset, load_spec, scratch_folder
from .package_io import MANIFEST, SPEC, PackageError
from .reader import LimelightError
from .writer import (
    ControlParameter,
    DropdownCtrlSpec,
    FigureContext,
    FigureSpec,
    FigureView,
    FigureViewBuilder,
    SliderCtrlSpec,
    TextControlParameterMatch,
    dataset_path,
    write_datasets,
)

FORMAT = "limelight-figure-package"
FORMAT_VERSION = 2
ZIP_SUFFIX = ".pfig"
FOLDER_SUFFIX = ".pfigf"
SUFFIXES = (FOLDER_SUFFIX, ZIP_SUFFIX)
PREVIEW = "preview.png"
_RESERVED = {MANIFEST, SPEC, PREVIEW}
# The share groups mpl_capture names for itself, numbered from a counter for
# the whole process; a name the script gave is none of these.
_AUTOMATIC_SHARE_GROUP = re.compile(r"(?:panel-\d+-\d+-\d+|share-[xy]-\d+(?:-(?:col|row)\d+)?)")


class FigurePackageError(PackageError):
    """A figure package cannot be written, or is not one that can be read."""


@contextlib.contextmanager
def _figure_errors() -> Iterator[None]:
    """What the shared package code refuses, refused as a FigurePackageError."""
    try:
        yield
    except FigurePackageError:
        raise
    except PackageError as error:
        raise FigurePackageError(str(error)) from None


@dataclass(frozen=True)
class DatasetReference:
    """A dataset the figure plots but does not hold, which the project must add."""

    dataset_id: str
    data_sha256: str
    columns: tuple[str, ...]


@dataclass
class FigurePackage:
    """A figure package as read: what `add_figure_package` registers."""

    path: Path
    figure: FigureSpec
    views: list[FigureView]
    datasets: list[Dataset]
    data_sha256: str
    references: list[DatasetReference] = dataclasses.field(default_factory=list)
    control_parameters: list[ControlParameter] = dataclasses.field(default_factory=list)


# --- the spec's encoding ----------------------------------------------------


def encode(value: Any) -> Any:
    """`value` as JSON data, each object tagged with its class's name (package_io.encode)."""
    with _figure_errors():
        return _io.encode(value)


def decode(data: Any, classes: dict[str, type] | None = None) -> Any:
    """The value `encode` wrote (package_io.decode)."""
    with _figure_errors():
        return _io.decode(data, classes)


def _data_digest(datasets: Sequence[dict[str, Any]], references: Sequence[dict[str, Any]]) -> str:
    """One SHA-256 over the identity of every dataset the figure draws, held or referred to."""
    parts = sorted(f"held:{entry['id']}\0{entry['dataSha256']}" for entry in datasets)
    parts += sorted(f"dataset:{entry['datasetId']}\0{entry['dataSha256']}" for entry in references)
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


# --- writing ----------------------------------------------------------------


def package_kind(path: str | os.PathLike[str]) -> str:
    """"zip" or "folder" from a figure package's name; FigurePackageError for any other name."""
    name = PurePath(path).name
    if name.endswith(FOLDER_SUFFIX):
        return "folder"
    if name.endswith(ZIP_SUFFIX):
        return "zip"
    raise FigurePackageError(f"{name}: a figure package is named *{ZIP_SUFFIX} or *{FOLDER_SUFFIX}")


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
    # The datasets the figure plots from files the script read are referred
    # to, not held: added to the scratch project so the figure can be, then
    # left out.
    shared = dict(figure.dataset.shared)
    for dataset in shared.values():
        scratch.add_dataset(dataset)
    figure_spec = _stable_share_groups(scratch.add_figure(figure))
    package_views = _checked_views(views, figure_spec.id)

    return _write_package(
        target,
        kind,
        figure_spec,
        package_views,
        scratch.datasets,
        shared,
        scratch.control_parameters,
        lambda: render_preview(figure.mpl_figure, figure_spec, context),
        overwrite=overwrite,
    )


def write_builder_figure_package(
    figure: Any,
    path: str | os.PathLike[str],
    *,
    context: FigureContext | None = None,
    views: Sequence[FigureView | FigureViewBuilder] = (),
    overwrite: bool = False,
) -> Path:
    """See `Figure.write_pfig`."""

    target = Path(path)
    kind = package_kind(target)
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
    figure_id = figure.id
    if any(getattr(action, "files", ()) for map_spec in figure.spec.map_specs for action in map_spec.actions):
        raise ValueError(
            f"figure {figure_id!r} draws a GeoJSON layer, which a figure package cannot carry yet; "
            "add the figure in the report"
        )
    # Added as a report adds it, into a project of its own that is never
    # written: what it registers is what the package holds.
    project = _writer.LimelightProject(title=figure.title, authors=["figure package"])
    figure_spec = project.add_figure(figure)
    package_views = _checked_views(views, figure_id)
    used = _used_dataset_ids(figure_spec, project.datasets)
    datasets = [dataset for dataset in project.datasets if dataset.id in used]
    return _write_package(
        target,
        kind,
        figure_spec,
        package_views,
        datasets,
        # A dataset the script read from a file is referred to, not held.
        {dataset.id: dataset for dataset in datasets if dataset.path is not None},
        project.control_parameters,
        lambda: _render_builder_preview(project, figure_id, figure_spec, context),
        overwrite=overwrite,
    )


def _used_dataset_ids(figure_spec: FigureSpec, datasets: Sequence[Any]) -> set[str]:
    """The ids of the datasets the figure draws from: its panels', tables' and maps'."""
    used: set[str] = set()
    for panel in figure_spec.panels:
        used.add(panel.data)
        for artist in [*panel.lines, *panel.scatters, *panel.stems]:
            if isinstance(artist, (str, tuple)):
                continue
            if artist.data is not None:
                used.add(artist.data)
        used.update(series.data for series in panel.time_series)
    used.update(table.data for table in figure_spec.table_views)
    # A map's layers are Dhall expressions, naming a dataset's columns as `id['column']`.
    expressions = [
        action if isinstance(action, str) else action.expression
        for map_spec in figure_spec.map_specs
        for action in map_spec.actions
    ]
    for dataset in datasets:
        if any(f'"{dataset.id}[' + "'" in expression for expression in expressions):
            used.add(dataset.id)
    return {item for item in used if item is not None}


def _render_builder_preview(project: Any, figure_id: str, figure_spec: FigureSpec, context: FigureContext | None) -> bytes:
    """The PNG preview, drawn as `LL pdf` draws the figure: the project written to a scratch folder and read back.

    It needs the `gui` extra, as `LL pdf` does.
    """
    import tempfile

    from .app import CSS_PIXELS_PER_INCH, GUI_MISSING_MESSAGE, LimelightRuntime, figure_aspect, figure_width_px
    from .reader import open_limelight
    from .semantic import validate_manifest_semantics

    try:
        from .qt_app import _static_figure_view
    except ImportError as error:
        raise FigurePackageError(f"a builder figure's preview: {GUI_MISSING_MESSAGE} ({error})") from error
    from .pdf_export import printed_page

    context = context if context is not None else FigureContext.from_project(project)
    saved = project.page, project.typography
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch) / "preview.llf"
        try:
            project.page, project.typography = context.page, context.typography
            project.write(folder)
        finally:
            project.page, project.typography = saved
        package = open_limelight(str(folder))
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets(manifest))
        runtime = LimelightRuntime(package, manifest)
        spec = runtime.figure_specs[figure_id]
        page = printed_page(runtime)
        width = figure_width_px(spec, page.content_width_px, CSS_PIXELS_PER_INCH)
        height = int(width * figure_aspect(spec))
        if spec.get("tableViewSpecs") and not spec.get("axesSpecs"):
            figure = _table_preview_figure(runtime, spec, width)
        else:
            figure = _static_figure_view(
                runtime,
                figure_id,
                figure_view_index=None,
                figure_view_actions=(),
                parameter_values=dict(runtime.control_parameter_values),
                width=width,
                height=height,
                layout_dpi=CSS_PIXELS_PER_INCH,
            )
        if context.draft_watermark:
            figure.text(
                0.5, 0.5, "DRAFT",
                transform=figure.transFigure, ha="center", va="center", rotation=30,
                fontsize=max(12.0, width / CSS_PIXELS_PER_INCH * 72.0 / 6.0),
                fontweight="bold", color="#808080", alpha=0.3, zorder=1000,
            )
        output = io.BytesIO()
        figure.savefig(output, format="png", dpi=context.preview_dpi, metadata={"Software": None})
        return output.getvalue()


def _table_preview_figure(runtime: Any, spec: dict[str, Any], width: int) -> Any:
    """A table figure's first table, with the cells `LL pdf` sets, drawn as a matplotlib table."""
    from matplotlib.figure import Figure

    from .app import (
        CSS_PIXELS_PER_INCH,
        table_view_column_formats,
        table_view_header_styles,
        table_view_row_limit,
    )

    table_spec = spec["tableViewSpecs"][0]
    preview = runtime.table_preview(
        table_spec["data"],
        table_spec.get("columns"),
        limit=table_view_row_limit(table_spec),
        column_formats=table_view_column_formats(table_spec),
    )
    headers = preview.headers or preview.columns
    row_height_px = 22
    height = row_height_px * (len(preview.rows) + 1 + (1 if preview.truncated else 0)) + 8
    figure = Figure(figsize=(width / CSS_PIXELS_PER_INCH, height / CSS_PIXELS_PER_INCH), dpi=CSS_PIXELS_PER_INCH)
    axes = figure.add_axes((0.0, 0.0, 1.0, 1.0))
    axes.set_axis_off()
    table = axes.table(
        cellText=preview.rows or [[""] * len(headers)],
        colLabels=headers,
        loc="upper center",
        cellLoc="left",
        colLoc="left",
        bbox=(0.0, 1.0 - row_height_px * (len(preview.rows) + 1) / height, 1.0, row_height_px * (len(preview.rows) + 1) / height),
    )
    table.auto_set_font_size(False)
    bold = "Bold" in table_view_header_styles(table_spec)
    # Each column as wide as its longest text, in proportion.
    lengths = [
        max(len(str(text)) for text in [header, *(row[index] for row in preview.rows)]) + 2
        for index, header in enumerate(headers)
    ]
    # A character is about 0.62 of the font size wide; shrink the type until every column fits.
    fontsize = min(9.0, (width / CSS_PIXELS_PER_INCH * 72.0) / (0.62 * sum(lengths)))
    for (row, column), cell in table.get_celld().items():
        cell.set_width(lengths[column] / sum(lengths))
        cell.set_fontsize(fontsize)
        cell.set_edgecolor("#d1d5db")
        if row == 0:
            cell.set_facecolor("#f3f4f6")
            if bold:
                cell.get_text().set_fontweight("bold")
    if preview.truncated:
        axes.text(0.0, 0.0, f"Showing {len(preview.rows)} of {preview.total_rows} rows.", fontsize=8, va="bottom")
    return figure


def _checked_views(views: Sequence[FigureView | FigureViewBuilder], figure_id: str) -> list[FigureView]:
    """The views a package holds: those given, or with none given, one plain
    view with the figure's id, which a story places as `@figure(figure-id)`."""
    if not views:
        return [FigureView(id=figure_id, ref=figure_id)]
    package_views = [_as_view(view, figure_id) for view in views]
    seen_view_ids = set()
    for view in package_views:
        if view.id in seen_view_ids:
            raise ValueError(f"two views are both called {view.id!r}")
        seen_view_ids.add(view.id)
    return package_views


def _write_package(
    target: Path,
    kind: str,
    figure_spec: FigureSpec,
    package_views: list[FigureView],
    datasets: Sequence[Dataset],
    shared: dict[str, Dataset],
    control_parameters: Sequence[ControlParameter],
    preview: Any,
    *,
    overwrite: bool,
) -> Path:
    """Write the figure's own datasets (not those it refers to), the manifest, spec and preview.

    A zip holds every file its datasets read; a folder holds the files the
    writer API and capture wrote, and names the script's own where they are.
    """
    references = _references(figure_spec, shared)
    used_parameters = used_control_parameter_ids(figure_spec)
    carried_parameters = [parameter for parameter in control_parameters if parameter.id in used_parameters]
    own = [dataset for dataset in datasets if dataset.id not in shared]
    held = [{"id": dataset.id, "path": dataset_path(dataset.id), "dataSha256": dataset.data_sha256} for dataset in own]
    spec = {
        "figure": encode(figure_spec),
        "views": encode(package_views),
        "controlParameters": encode(carried_parameters),
    }
    manifest = {
        "format": FORMAT,
        "formatVersion": FORMAT_VERSION,
        "figureId": figure_spec.id,
        "dataSha256": _data_digest(held, references),
        "datasets": sorted(held, key=lambda entry: entry["id"]),
        "datasetReferences": references,
        "preview": PREVIEW,
    }
    members: dict[str, Path | bytes] = {
        MANIFEST: _io.json_bytes(manifest),
        SPEC: _io.json_bytes(spec),
        PREVIEW: preview(),
    }
    if target.exists() or target.is_symlink():
        if not overwrite:
            raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
    if kind == "zip":
        with tempfile.TemporaryDirectory(prefix="limelight-pfig-") as tmp:
            staged = Path(tmp)
            write_datasets(own, staged, bundle=True)
            for item in sorted(staged.rglob("*")):
                if item.is_file():
                    members[item.relative_to(staged).as_posix()] = item
            with _figure_errors():
                _io.replace_with(target, members, as_zip=True, overwrite=overwrite)
        return target
    # A folder is written where it is: the paths its datasets name outside
    # it are relative to where its .ssrec files are.
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(target)
    elif target.exists() or target.is_symlink():
        target.unlink()
    target.mkdir(parents=True)
    write_datasets(own, target, bundle=False)
    for name, data in members.items():
        assert isinstance(data, bytes)
        (target / name).write_bytes(data)
    return target


def used_control_parameter_ids(value: Any) -> set[str]:
    """The ids of the control parameters `value` (a figure, or any part of one) names:
    in a `visible_when=` match, or as the parameter a form's dropdown or slider sets."""
    found: set[str] = set()

    def walk(item: Any) -> None:
        if isinstance(item, (TextControlParameterMatch, DropdownCtrlSpec, SliderCtrlSpec)):
            found.add(item.control_parameter)
        elif dataclasses.is_dataclass(item) and not isinstance(item, type):
            for item_field in dataclasses.fields(item):
                walk(getattr(item, item_field.name))
        elif isinstance(item, (list, tuple)):
            for element in item:
                walk(element)
        elif isinstance(item, dict):
            for element in item.values():
                walk(element)

    walk(value)
    return found


def _references(figure_spec: FigureSpec, shared: dict[str, Dataset]) -> list[dict[str, Any]]:
    """Each dataset the figure's artists plot from but the package does not hold, with the columns they use."""
    used: dict[str, set[str]] = {}
    for panel in figure_spec.panels:
        for artist in [*panel.lines, *panel.scatters, *panel.stems]:
            if isinstance(artist, (str, tuple)):
                continue
            data = artist.data or panel.data
            # An artist with no x of its own is drawn against the panel's.
            x = artist.x if artist.x is not None else getattr(panel, "x", None)
            if data in shared:
                columns = used.setdefault(data, set())
                columns.add(artist.array)
                if x is not None:
                    columns.add(x)
                for extra in (getattr(artist, "color_by", None), getattr(artist, "size_by", None)):
                    if extra is not None:
                        columns.add(extra)
        for series in panel.time_series:
            if series.data in shared:
                used.setdefault(series.data, set()).add(series.array)
    return [
        {"datasetId": dataset_id, "dataSha256": shared[dataset_id].data_sha256, "columns": sorted(columns)}
        for dataset_id, columns in sorted(used.items())
    ]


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
        with warnings.catch_warnings():
            # A colour bar's axes do not take part in the tight layout the
            # copy was given; for a draft preview, matplotlib's best is enough.
            warnings.filterwarnings("ignore", message=".*not compatible with tight_layout.*", category=UserWarning)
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


def read_figure_package(path: str | os.PathLike[str]) -> FigurePackage:
    """The figure, views and datasets of the figure package at `path`, every dataset checked.

    A zip is extracted whole, into limelight's scratch folder (removed when
    the process ends), and its datasets confined to it; a folder is read
    where it is."""
    package_path = Path(path)
    if package_path.is_dir():
        return _read(package_path, package_path, confine="checked")
    if not zipfile.is_zipfile(package_path):
        raise FigurePackageError(f"{package_path}: not a figure package (neither a folder nor a zip)")
    root = Path(tempfile.mkdtemp(prefix="pfig-", dir=scratch_folder()))
    with zipfile.ZipFile(package_path) as archive:
        for info in archive.infolist():
            with _figure_errors():
                _io.check_member_name(info.filename.rstrip("/"), str(package_path), set())
        archive.extractall(root)
    return _read(package_path, root, confine=True)


def _read(package_path: Path, root: Path, *, confine: bool | str) -> FigurePackage:
    def load(name: str) -> Any:
        import json

        try:
            return json.loads((root / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise FigurePackageError(f"{package_path}: there is no {name} in the package") from None
        except (UnicodeDecodeError, ValueError) as error:
            raise FigurePackageError(f"{package_path}: {name} is not JSON: {error}") from None

    manifest = load(MANIFEST)
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise FigurePackageError(f"{package_path}: {MANIFEST} is not a figure package's")
    if manifest.get("formatVersion") != FORMAT_VERSION:
        raise FigurePackageError(
            f"{package_path}: figure package format version {manifest.get('formatVersion')!r}, made by an older "
            f"Limelight; this one reads version {FORMAT_VERSION}: rebuild it"
        )
    held = _held_entries(manifest, package_path)
    references = _reference_entries(manifest, package_path)
    if manifest.get("dataSha256") != _data_digest(held, references):
        raise FigurePackageError(f"{package_path}: dataSha256 does not match the datasets the manifest lists")

    spec = load(SPEC)
    if not isinstance(spec, dict):
        raise FigurePackageError(f"{package_path}: {SPEC} is not an object")
    classes = _io.allowed_classes()
    expect = _io.expect
    with _figure_errors():
        figure = expect(_io.decode(spec.get("figure"), classes), FigureSpec, "figure")
        views = [expect(view, FigureView, "a view") for view in expect(_io.decode(spec.get("views", []), classes), list, "views")]
        control_parameters = [
            expect(item, ControlParameter, "a control parameter")
            for item in expect(_io.decode(spec.get("controlParameters", []), classes), list, "controlParameters")
        ]
    for parameter in control_parameters:
        if not isinstance(parameter.id, str) or not isinstance(getattr(parameter.data_type, "expression", None), str):
            raise FigurePackageError(f"{package_path}: control parameter {parameter.id!r} is not one")
    if manifest.get("figureId") != figure.id:
        raise FigurePackageError(f"{package_path}: the manifest and the spec name different figures")
    for view in views:
        if view.ref != figure.id or not isinstance(view.id, str):
            raise FigurePackageError(f"{package_path}: view {view.id!r} is not a named view of figure {figure.id!r}")

    datasets = []
    for entry in held:
        ssrec = root / entry["path"]
        try:
            spec_of = load_spec(ssrec, confine=confine, what=f"{package_path}: dataset {entry['path']}")
        except LimelightError as error:
            raise FigurePackageError(str(error)) from error
        if spec_of.id != entry["id"]:
            raise FigurePackageError(f"{package_path}: {entry['path']} is dataset {spec_of.id!r}, not {entry['id']!r}")
        dataset = Dataset(spec_of)
        if dataset.data_sha256 != entry["dataSha256"]:
            raise FigurePackageError(f"{package_path}: dataset {entry['id']!r} is not the data the manifest gives")
        datasets.append(dataset)

    for text, what in _dhall_fragments(figure, views, control_parameters):
        with _figure_errors():
            _io.check_no_imports(text, f"{package_path}: {what}")

    return FigurePackage(
        path=package_path,
        figure=figure,
        views=views,
        datasets=datasets,
        data_sha256=manifest["dataSha256"],
        control_parameters=control_parameters,
        references=[
            DatasetReference(entry["datasetId"], entry["dataSha256"], tuple(entry["columns"])) for entry in references
        ],
    )


def _held_entries(manifest: dict[str, Any], package_path: Path) -> list[dict[str, Any]]:
    entries = manifest.get("datasets", [])
    if not isinstance(entries, list):
        raise FigurePackageError(f"{package_path}: manifest datasets is not a list")
    seen = set()
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("id"), str)
            or entry.get("path") != dataset_path(entry["id"])
            or not _io.is_sha256(entry.get("dataSha256"))
        ):
            raise FigurePackageError(f"{package_path}: manifest datasets holds an entry that is not one")
        if entry["id"] in seen:
            raise FigurePackageError(f"{package_path}: manifest lists dataset {entry['id']!r} twice")
        seen.add(entry["id"])
    return entries


def _reference_entries(manifest: dict[str, Any], package_path: Path) -> list[dict[str, Any]]:
    entries = manifest.get("datasetReferences", [])
    if not isinstance(entries, list):
        raise FigurePackageError(f"{package_path}: manifest datasetReferences is not a list")
    seen = set()
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("datasetId"), str)
            or not _io.is_sha256(entry.get("dataSha256"))
            or not isinstance(entry.get("columns"), list)
            or not all(isinstance(column, str) for column in entry["columns"])
        ):
            raise FigurePackageError(f"{package_path}: manifest datasetReferences holds an entry that is not one")
        if entry["datasetId"] in seen:
            raise FigurePackageError(f"{package_path}: manifest refers to dataset {entry['datasetId']!r} twice")
        seen.add(entry["datasetId"])
    return entries


def _dhall_fragments(
    figure: FigureSpec,
    views: list[FigureView],
    control_parameters: list[ControlParameter],
) -> Iterator[tuple[str, str]]:
    """Everything of the package that becomes Dhall in the project, as the project will render it."""
    try:
        yield figure.render(), f"figure {figure.id!r}"
        for view in views:
            yield view.render(), f"view {view.id!r}"
        for parameter in control_parameters:
            yield parameter.render(), f"control parameter {parameter.id!r}"
    except PackageError:
        raise
    except Exception as error:  # noqa: BLE001 - a value the writer refuses to render is a bad package
        raise FigurePackageError(f"{figure.id!r}: the figure package holds a value Limelight cannot write: {error}") from None


def add_figure_package(project: Any, path: str | os.PathLike[str]) -> FigureSpec:
    """See `LimelightProject.add_figure_package`."""
    package = read_figure_package(path)
    if any(spec.id == package.figure.id for spec in project.figures):
        raise ValueError(f"{path}: this project already has a figure {package.figure.id!r}")
    view_ids = {view.id for view in project.figure_views if view.id is not None}
    for view in package.views:
        if view.id in view_ids:
            raise ValueError(f"{path}: this project already has a figure view {view.id!r}")
    for reference in package.references:
        _check_reference(project, path, reference)
    for dataset in package.datasets:
        if dataset.id in project._datasets:
            raise ValueError(
                f"{path}: this project already has a dataset {dataset.id!r}. Data two figures share is a "
                "dataset each figure plots from (read_dataset) and the report adds; otherwise give "
                "each figure a dataset_id of its own"
            )
    for parameter in package.control_parameters:
        existing = next((item for item in project.control_parameters if item.id == parameter.id), None)
        if existing is not None and existing != parameter:
            raise ValueError(
                f"{path}: the figure uses control parameter {parameter.id!r} ({parameter.label!r}), but this "
                f"project has a different one under that id ({existing.label!r}); declare it once, in a module "
                "the figure script and the report both import"
            )

    for parameter in package.control_parameters:
        project.add_control_parameter(parameter)

    for dataset in package.datasets:
        project.add_dataset(dataset)
    project._add_figure_spec(package.figure)
    for view in package.views:
        project.add_figure_view(view)
    return package.figure


def _check_reference(project: Any, path: str | os.PathLike[str], reference: DatasetReference) -> None:
    """The project must have the dataset the figure was drawn from: same id, same data, every column."""
    added = project._datasets.get(reference.dataset_id)
    if added is None:
        raise ValueError(
            f"{path}: the figure plots dataset {reference.dataset_id!r}: add it first, "
            "with project.add_dataset(...)"
        )
    if added.data_sha256 != reference.data_sha256:
        raise ValueError(
            f"{path}: the figure was drawn from other data than this project's dataset {reference.dataset_id!r} "
            f"({added.path}); one of the two is stale"
        )
    missing = sorted(set(reference.columns) - set(added.columns))
    if missing:
        raise ValueError(f"{path}: dataset {reference.dataset_id!r} has no column {', '.join(map(repr, missing))}")


__all__ = [
    "DatasetReference",
    "FOLDER_SUFFIX",
    "FORMAT_VERSION",
    "FigurePackage",
    "FigurePackageError",
    "ZIP_SUFFIX",
    "add_figure_package",
    "package_kind",
    "read_figure_package",
    "render_preview",
    "write_builder_figure_package",
    "write_figure_package",
]
