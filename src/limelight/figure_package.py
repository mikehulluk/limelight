"""Figure packages: one figure, compiled, in a file of its own (`.pfig`, `.pfigf`).

A figure package is what lets each figure of a report be its own build step
(doc/design/incremental-building.md, "The figure package"). A figure script
captures its figure and writes it with `CapturingFigure.write_pfig`; the
report's build adds it with `LimelightProject.add_figure_package`, which
needs neither matplotlib nor the script.

The format is pfig's (the `pfig` package, in the lightspeed repository;
pfig/doc/pfig-format.md, version 3): one document, `spec.json`, the
figure's seriessource recordings and a preview. pfig reads, writes and
checks it; this module is limelight's side of it:

- writing: the figure, captured or built, is added to a project of its own
  as a report would add it, its `FigureSpec` read back as the manifest's
  JSON and turned into pfig's model (`pfig_adapter.to_pfig`), and written
  by `pfig.write` with a preview drawn here;
- reading: `pfig.open` (which checks the package and its held data), then
  `pfig.check` against the project's datasets for those the figure refers
  to, then the model turned back into the writer's `FigureSpec`
  (`figure_from_pfig`) for the project to render.

A zip (`.pfig`) holds copies of every file its datasets read. A folder
(`.pfigf`) names its datasets' files where they are, so the files the
writer API and capture wrote to limelight's scratch folder (removed when
the process ends) are first saved beside it, in `<name>-data/`.

Writing the same figure twice writes the same bytes: pfig's JSON and zip
are deterministic, and the preview has no matplotlib metadata.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import os
import re
import shutil
import tempfile
import warnings
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

import pfig
import seriessource as ss

from . import pfig_adapter
from . import writer as _writer
from .datasets import Dataset, _in_scratch, save_dataset
from .package_io import PackageError
from .writer import (
    AxisDataType,
    CellStyleRule,
    ColumnFormat,
    ColumnWidth,
    ControlParameter,
    DropdownCtrlSpec,
    FigureContext,
    FigureSize,
    FigureSpec,
    FigureView,
    FigureViewAction,
    FigureViewBuilder,
    FormSpec,
    ImageArtist,
    ImageWidth,
    LineArtist,
    MapSpec,
    Panel,
    PlotArrow,
    ScatterArtist,
    SliderCtrlSpec,
    StemArtist,
    TableViewSpec,
    TextControlParameterMatch,
    TimeSeriesArtist,
)

FORMAT_VERSION = pfig.FORMAT_VERSION
ZIP_SUFFIX = pfig.ZIP_SUFFIX
FOLDER_SUFFIX = pfig.FOLDER_SUFFIX
SUFFIXES = (FOLDER_SUFFIX, ZIP_SUFFIX)
PREVIEW = "preview.png"
# The share groups mpl_capture names for itself, numbered from a counter for
# the whole process; a name the script gave is none of these.
_AUTOMATIC_SHARE_GROUP = re.compile(r"(?:panel-\d+-\d+-\d+|share-[xy]-\d+(?:-(?:col|row)\d+)?)")


class FigurePackageError(PackageError):
    """A figure package cannot be written, or is not one that can be read."""


@contextlib.contextmanager
def _figure_errors() -> Iterator[None]:
    """What pfig, or the format, refuses, refused as a FigurePackageError."""
    try:
        yield
    except FigurePackageError:
        raise
    except (pfig.Error, pfig_adapter.AdapterError, PackageError) as error:
        raise FigurePackageError(str(error)) from None


def package_kind(path: str | os.PathLike[str]) -> str:
    """"zip" or "folder" from a figure package's name; FigurePackageError for any other name."""
    with _figure_errors():
        return pfig.package_kind(path)


# --- writing ----------------------------------------------------------------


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
    """Write `figure`, captured (`CapturingFigure`) or built (`Figure`), as
    the figure package `path`; return `path`. See `CapturingFigure.write_pfig`
    and `Figure.write_pfig`.

    It holds the figure's own datasets and refers to those it draws from a
    file (`read_dataset`), which the report adds. A zip holds every file its
    datasets read; a folder names them where they are (the files the writer
    API and capture wrote are saved first, in `<name>-data/` beside it).
    pfig checks everything against the data before anything is written.
    """

    target = Path(path)
    kind = package_kind(target)
    if (target.exists() or target.is_symlink()) and not overwrite:
        raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
    # Added as a report adds it, into a project of its own that is never
    # written: what it registers is what the package holds.
    if isinstance(figure, _writer.Figure):
        project = _writer.LimelightProject(title=figure.title, authors=["figure package"])
        figure_spec = project.add_figure(figure)
        shared = {dataset.id: dataset for dataset in project.datasets if dataset.path is not None}

        def preview() -> bytes:
            return _render_builder_preview(project, figure.id, figure_spec, context)
    else:
        project = _writer.LimelightProject(title="figure package", authors=["figure package"])
        # Added so the figure can be, then referred to.
        shared = dict(figure.dataset.shared)
        for dataset in shared.values():
            project.add_dataset(dataset)
        figure_spec = _stable_share_groups(project.add_figure(figure))

        def preview() -> bytes:
            return render_preview(figure.mpl_figure, figure_spec, context or FigureContext.default())

    package_views = _checked_views(views, figure_spec.id)
    datasets = {dataset.id: dataset for dataset in project.datasets}
    with _figure_errors():
        package = pfig_adapter.to_pfig(
            pfig_adapter.evaluate(figure_spec.render()),
            [pfig_adapter.evaluate(view.render()) for view in package_views],
            {item.id: pfig_adapter.evaluate(item.render()) for item in project.control_parameters},
            {dataset_id: dataset.spec for dataset_id, dataset in datasets.items()},
            held=[dataset_id for dataset_id in datasets if dataset_id not in shared],
        )
    recordings = {item.id: datasets[item.id].spec for item in package.datasets}
    if kind == "folder":
        recordings = _durable(recordings, package, target)
    png = preview()
    with _figure_errors():
        return pfig.write(target, package, recordings, preview_png=png, overwrite=overwrite)


def _durable(recordings: dict[str, ss.RecordingSpec], package: pfig.FigurePackage,
             target: Path) -> dict[str, ss.RecordingSpec]:
    """A folder package names its held datasets' files where they are: those
    in limelight's scratch folder are saved first in `<name>-data/` beside
    it (replacing what an earlier write saved there), so they outlast this
    process."""
    folder = target.with_name(f"{target.name}-data")
    shutil.rmtree(folder, ignore_errors=True)
    durable = dict(recordings)
    for item in package.datasets:
        spec = recordings[item.id]
        if isinstance(item, pfig.HeldDataset) and any(_in_scratch(file) for file in spec.files()):
            durable[item.id] = save_dataset(spec, folder, item.id, bundle=True)
    return durable


def _render_builder_preview(project: Any, figure_id: str, figure_spec: FigureSpec, context: FigureContext | None) -> bytes:
    """The PNG preview, drawn as `LL pdf` draws the figure: the project written to a scratch folder and read back.

    It needs the `gui` extra, as `LL pdf` does.
    """
    from .app import CSS_PIXELS_PER_INCH, GUI_MISSING_MESSAGE, LimelightRuntime, figure_aspect, figure_width_px
    from .reader import open_limelight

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
        manifest, _ = package.checked()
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


def read_figure_package(path: str | os.PathLike[str]) -> pfig.OpenedPackage:
    """The figure package at `path`, read and checked by `pfig.open`: its
    document, its held recordings (`held`, by id) and what is drawn from
    them. A zip is read from a scratch folder, which `close()` removes; its
    held recordings read their files from there until then."""
    with _figure_errors():
        return pfig.open(path)


def add_figure_package(project: Any, path: str | os.PathLike[str]) -> FigureSpec:
    """See `LimelightProject.add_figure_package`."""
    opened = read_figure_package(path)
    package = opened.package
    figure_id = package.figure.id
    if any(spec.id == figure_id for spec in project.figures):
        raise ValueError(f"{path}: this project already has a figure {figure_id!r}")
    view_ids = {view.id for view in project.figure_views if view.id is not None}
    for view in package.views:
        if view.id in view_ids:
            raise ValueError(f"{path}: this project already has a figure view {view.id!r}")
    for dataset in package.datasets:
        if isinstance(dataset, pfig.ReferencedDataset):
            if dataset.id not in project._datasets:
                raise ValueError(f"{path}: the figure plots dataset {dataset.id!r}: add it first, with "
                                 "project.add_dataset(...)")
        elif dataset.id in project._datasets:
            raise ValueError(
                f"{path}: this project already has a dataset {dataset.id!r}. Data two figures share is a "
                "dataset each figure plots from (read_dataset) and the report adds; otherwise give "
                "each figure a dataset_id of its own"
            )
    recordings = {**opened.held, **{dataset_id: dataset.spec for dataset_id, dataset in project._datasets.items()
                                    if dataset_id not in opened.held}}
    try:
        pfig.check(package, recordings)
    except pfig.Error as error:
        raise ValueError(f"{path}: {error}") from None
    with _figure_errors():
        figure_spec, views, parameters = figure_from_pfig(package, recordings)
    for parameter in package.parameters:
        existing = next((item for item in project.control_parameters if item.id == parameter.id), None)
        if existing is not None and pfig_adapter.parameter(pfig_adapter.evaluate(existing.render())) != parameter:
            raise ValueError(
                f"{path}: the figure uses control parameter {parameter.id!r} ({parameter.label!r}), but this "
                f"project has a different one under that id ({existing.label!r}); declare it once, in a module "
                "the figure script and the report both import"
            )

    for parameter in parameters:
        project.add_control_parameter(parameter)
    for dataset in package.datasets:
        if isinstance(dataset, pfig.HeldDataset):
            project.add_dataset(Dataset(opened.held[dataset.id]))
    project._add_figure_spec(figure_spec)
    for view in views:
        project.add_figure_view(view)
    # A zip's held recordings read their files from its scratch folder, which
    # lives as long as the package is open: as long as the project.
    project._opened_figure_packages.append(opened)
    return figure_spec


# --- pfig's model as the writer's figure --------------------------------------
#
# The project renders its figures as Dhall, from the writer's classes: a
# package's figure is turned into them here, the one way back from the
# format (writing goes through pfig_adapter.to_pfig, the one way there).


def _refuse(text: str) -> None:
    raise FigurePackageError(text)


def _bounds(range_: pfig.NumberRange | pfig.TimeRange) -> tuple[Any, Any]:
    if isinstance(range_, pfig.NumberRange):
        return range_.lower, range_.upper
    return range_.start, range_.end


def _axis(axis: Any) -> AxisDataType:
    common = {"label": axis.label, "share_group": axis.share_group, "inverted": axis.inverted}
    if isinstance(axis, pfig.DiscreteAxis):
        return AxisDataType.discrete(**common, categories=axis.categories)
    if isinstance(axis, pfig.TimeAxis):
        return AxisDataType.time_series(**common, calendar=pfig_adapter.CALENDAR_NAMES.get(axis.calendar or "instant"))
    return AxisDataType.continuous(**common, unit=axis.unit, scale="Log" if axis.scale == "log" else "Linear")


def _match(condition: pfig.VisibleWhen | None) -> TextControlParameterMatch | None:
    if condition is None:
        return None
    return TextControlParameterMatch(control_parameter=condition.parameter, value=str(condition.equals))


def _decoration(decoration: Any) -> _writer.AxesAction:
    if isinstance(decoration, (pfig.XSpan, pfig.YSpan)):
        lower, upper = _bounds(decoration.range)
        make = (_writer.axes_action_add_axis_window_decorator if isinstance(decoration, pfig.XSpan)
                else _writer.axes_action_add_y_axis_window_decorator)
        return make(lower=lower, upper=upper, label=decoration.label, color=decoration.color, alpha=decoration.alpha,
                    linewidth=decoration.line_width)
    if isinstance(decoration, pfig.Rect):
        (x_lower, x_upper), (y_lower, y_upper) = _bounds(decoration.x_range), _bounds(decoration.y_range)
        return _writer.axes_action_add_rect_decorator(x_lower=x_lower, x_upper=x_upper, y_lower=y_lower,
                                                      y_upper=y_upper, label=decoration.label,
                                                      color=decoration.color, alpha=decoration.alpha)
    return _writer.axes_action_add_annotation(PlotArrow(start=tuple(decoration.start), end=tuple(decoration.end)),
                                              label=decoration.label, color=decoration.color,
                                              label_offset=decoration.label_offset, label_at=decoration.label_at)


def _limits(name: str, range_: Any) -> _writer.AxesAction:
    lower, upper = _bounds(range_)
    make = _writer.axes_action_set_x_limits if name == "x" else _writer.axes_action_set_y_limits
    return make(lower, upper)


# The order the writer draws a panel's artists in, by kind.
_ARTIST_ORDER = (pfig.Image, pfig.Line, pfig.Scatter, pfig.Stem, pfig.TimeSeries)


def _panel(panel: pfig.Panel, recordings: Mapping[str, ss.RecordingSpec]) -> Panel:
    order = [next(index for index, kind in enumerate(_ARTIST_ORDER) if isinstance(artist, kind))
             for artist in panel.artists]
    if order != sorted(order):
        _refuse(f"panel {panel.id!r} draws its artists in an order a project cannot keep: images, then lines, "
                "scatters, stems and timeSeries, each kind together")

    def x_of(artist: Any) -> str:
        # A scatter's and a stem's x is said in a project: the table's x column when the format leaves it out.
        if artist.x is not None:
            return artist.x
        table = recordings[artist.data].table_of(artist.y)
        if table.x is None:
            _refuse(f"panel {panel.id!r}: a {artist.KIND} of table {table.name!r}, which has no x column, needs "
                    "its x said")
        return table.x

    images, lines, scatters, stems, series = [], [], [], [], []
    for artist in panel.artists:
        common = {"label": artist.label, "visible_when": _match(artist.visible_when)}
        if isinstance(artist, pfig.Image):
            images.append(ImageArtist(
                data=artist.data, image=artist.image, **common, colormap=artist.colormap, vmin=artist.vmin,
                vmax=artist.vmax, scale=artist.scale, colorbar=artist.colorbar, color_label=artist.color_label,
                interpolation=artist.interpolation, aspect=artist.aspect, alpha=artist.alpha,
                missing_color=artist.missing_color))
        elif isinstance(artist, pfig.Line):
            fill = artist.fill
            lines.append(LineArtist(
                array=artist.y, data=artist.data, x=artist.x, **common, alpha=artist.alpha, color=artist.color,
                linestyle=artist.line_style, linewidth=artist.line_width, draw_style=artist.draw_style,
                marker=artist.marker, missing_marker=artist.missing_marker,
                fill_color=None if fill is None else fill.color, fill_alpha=None if fill is None else fill.alpha,
                fill_baseline=None if fill is None else fill.baseline))
        elif isinstance(artist, pfig.Scatter):
            scatters.append(ScatterArtist(
                array=artist.y, data=artist.data, x=x_of(artist), **common, color_by=artist.color_by,
                size_by=artist.size_by, color=artist.color, marker=artist.marker, alpha=artist.alpha,
                size=artist.size, colorbar=artist.colorbar, color_label=artist.color_label,
                edge_color=artist.edge_color, edge_width=artist.edge_width))
        elif isinstance(artist, pfig.Stem):
            stems.append(StemArtist(array=artist.y, data=artist.data, x=x_of(artist), **common,
                                    baseline=artist.baseline, color=artist.color))
        else:
            series.append(TimeSeriesArtist(
                data=artist.data, array=artist.y, **common, target_buckets=artist.target_buckets,
                color=artist.color, fill_color=artist.fill_color, fill_alpha=artist.fill_alpha,
                missing_marker=artist.missing_marker))
    actions = [_limits(name, axis.limits) for name, axis in (("x", panel.x), ("y", panel.y))
               if getattr(axis, "limits", None) is not None]
    actions += [_decoration(decoration) for decoration in panel.decorations]
    frame = panel.frame
    # A panel of one dataset says it once, as a project's own panels do.
    # (A timeSeries and an image always say theirs.)
    used = {artist.data for artist in panel.artists}
    data = used.pop() if len(used) == 1 else None
    if data is not None:
        lines, scatters, stems = ([dataclasses.replace(artist, data=None) for artist in kind]
                                  for kind in (lines, scatters, stems))
    return Panel(
        id=panel.id, data=data, lines=lines, scatters=scatters, stems=stems, time_series=series, images=images,
        actions=actions, x_axis=_axis(panel.x), y_axis=_axis(panel.y), title=panel.title, caption=panel.caption,
        height=panel.height, legend=panel.legend,
        frame=None if frame is None else (frame.left, frame.bottom, frame.width, frame.height))


def _table(table: pfig.Table, figure_id: str, number: int, recordings: Mapping[str, ss.RecordingSpec]) -> TableViewSpec:
    if table.table is not None and len(recordings[table.data].tables) > 1:
        _refuse(f"table {number} of figure {figure_id!r} shows table {table.table!r} of dataset {table.data!r}, "
                "which has several: a project's table shows a dataset of one table")

    def width(value: Any) -> ColumnWidth | None:
        if value is None:
            return None
        if isinstance(value, pfig.Auto):
            return ColumnWidth.auto()
        if isinstance(value, pfig.Millimetres):
            return ColumnWidth.mm(value.value)
        return ColumnWidth.share(value.value)

    return TableViewSpec(
        id=f"{figure_id}-table{'' if number == 1 else number}", data=table.data,
        columns=None if table.columns is None else list(table.columns), title=table.title, caption=table.caption,
        row_limit=table.row_limit,
        column_formats=[ColumnFormat(column=item.column, alignment=None if item.alignment is None
                                     else item.alignment.capitalize(), format=item.format, width=width(item.width))
                        for item in table.column_formats],
        header_style=[style.capitalize() for style in table.header_style],
        cell_styles=[CellStyleRule(styles=[style.capitalize() for style in rule.styles], row=rule.row,
                                   column=rule.column) for rule in table.cell_styles])


def _map(map_: pfig.Map, figure_id: str, number: int) -> MapSpec:
    actions = []
    if map_.limits is not None:
        limits = map_.limits
        actions.append(_writer.map_action_set_limits(
            longitude_lower=limits.longitude_lower, longitude_upper=limits.longitude_upper,
            latitude_lower=limits.latitude_lower, latitude_upper=limits.latitude_upper))
    for index, points in enumerate(map_.points, start=1):
        actions.append(_writer.map_action_add_dataset_scatter(
            id=f"{points.data}-points{'' if index == 1 else index}", data=points.data, longitude=points.longitude,
            latitude=points.latitude, label=points.label, color_by=points.color_by, size_by=points.size_by))
    return MapSpec(id=f"{figure_id}-map{'' if number == 1 else number}", actions=actions, title=map_.title,
                   caption=map_.caption)


def _parameter(parameter: Any) -> ControlParameter:
    if isinstance(parameter, pfig.DiscreteParameter):
        return ControlParameter.discrete(id=parameter.id, label=parameter.label, default=parameter.default,
                                         options=[(option.value, option.label) for option in parameter.options])
    make = ControlParameter.integer if isinstance(parameter, pfig.IntegerParameter) else ControlParameter.float
    return make(id=parameter.id, label=parameter.label, default=parameter.default, min=parameter.min,
                max=parameter.max)


def figure_from_pfig(
    package: pfig.FigurePackage, recordings: Mapping[str, ss.RecordingSpec]
) -> tuple[FigureSpec, list[FigureView], list[ControlParameter]]:
    """The writer's figure, views and control parameters of a package (its
    `recordings` say a scatter's or stem's x when the format leaves it to the
    table's x column)."""
    figure = package.figure
    size = None
    if figure.size is not None:
        width = figure.size.width
        if width is not None:
            width = (ImageWidth.millimetres(width.value) if isinstance(width, pfig.Millimetres)
                     else ImageWidth.percent(width.value))
        size = FigureSize(width=width, aspect=figure.size.aspect)
    controls_seen: set[str] = set()
    forms = []
    for number, form in enumerate(figure.forms, start=1):
        controls = []
        for control in form.controls:
            control_id = f"{control.parameter}-control"
            counter = 2
            while control_id in controls_seen:
                control_id, counter = f"{control.parameter}-control{counter}", counter + 1
            controls_seen.add(control_id)
            kind = DropdownCtrlSpec if isinstance(control, pfig.Dropdown) else SliderCtrlSpec
            controls.append(kind(id=control_id, control_parameter=control.parameter, label=control.label))
        forms.append(FormSpec(controls=controls, title=form.title, caption=form.caption,
                              id=f"{figure.id}-controls{'' if number == 1 else number}"))
    figure_spec = FigureSpec(
        id=figure.id, title=figure.title, caption=figure.caption, size=size,
        panels=[_panel(panel, recordings) for panel in figure.panels],
        map_specs=[_map(map_, figure.id, number) for number, map_ in enumerate(figure.maps, start=1)],
        table_views=[_table(table, figure.id, number, recordings)
                     for number, table in enumerate(figure.tables, start=1)],
        forms=forms)
    views = []
    for view in package.views:
        actions = []
        for action in view.actions:
            axes_action = (_limits(action.axis, action.range) if isinstance(action, pfig.SetLimits)
                           else _decoration(action.decoration))
            actions.append(FigureViewAction(ref=action.panel, action=axes_action))
        views.append(FigureView(id=view.id, ref=figure.id, actions=actions))
    return figure_spec, views, [_parameter(parameter) for parameter in package.parameters]


__all__ = [
    "FOLDER_SUFFIX",
    "FORMAT_VERSION",
    "FigurePackageError",
    "ZIP_SUFFIX",
    "add_figure_package",
    "figure_from_pfig",
    "package_kind",
    "read_figure_package",
    "render_preview",
    "write_figure_package",
]
