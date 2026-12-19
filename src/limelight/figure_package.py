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
  as a report would add it, which holds it as pfig's model; its document
  (`LimelightProject.figure_document`) is written by `pfig.write`, with a
  preview drawn here;
- reading: `pfig.open` (which checks the package and its held data), then
  `pfig.check` against the project's datasets for those the figure refers
  to; the project holds the package's figure, views and parameters as
  they are.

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
from pathlib import Path
from typing import Any, Iterator, Sequence

import pfig
import seriessource as ss

from . import writer as _writer
from .datasets import Dataset, _in_scratch, save_dataset
from .package_io import PackageError
from .errors import LimelightError
from .semantic import check_figures
from .writer import FigureContext, FigureViewBuilder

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
    except (pfig.Error, PackageError) as error:
        raise FigurePackageError(str(error)) from None


# --- writing ----------------------------------------------------------------


def _stable_share_groups(figure: pfig.Figure) -> pfig.Figure:
    """The figure with mpl_capture's automatic share-group names made `<figure id>-share-<n>`.

    Those names come from a counter for the whole process, so the same figure
    built after another would otherwise write different bytes; named after
    the figure, they cannot meet another figure's groups either.
    """
    renamed: dict[str, str] = {}

    def stable(axis: Any) -> Any:
        if axis.share_group is None or not _AUTOMATIC_SHARE_GROUP.fullmatch(axis.share_group):
            return axis
        name = renamed.setdefault(axis.share_group, f"{figure.id}-share-{len(renamed) + 1}")
        return dataclasses.replace(axis, share_group=name)

    panels = [dataclasses.replace(panel, x=stable(panel.x), y=stable(panel.y)) for panel in figure.panels]
    return dataclasses.replace(figure, panels=panels)


def write_figure_package(
    figure: Any,
    path: str | os.PathLike[str],
    *,
    context: FigureContext | None = None,
    views: Sequence[FigureViewBuilder] = (),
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
    with _figure_errors():
        kind = pfig.package_kind(target)
    if (target.exists() or target.is_symlink()) and not overwrite:
        raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
    # Added as a report adds it, into a project of its own that is never
    # written: what it registers is what the package holds.
    if isinstance(figure, _writer.Figure):
        project = _writer.LimelightProject(title=figure.title, authors=["figure package"])
        model = project.add_figure(figure)
        shared = {dataset.id: dataset for dataset in project.datasets if dataset.path is not None}
    else:
        project = _writer.LimelightProject(title="figure package", authors=["figure package"])
        # Added so the figure can be, then referred to.
        shared = dict(figure.dataset.shared)
        for dataset in shared.values():
            project.add_dataset(dataset)
        model = project.add_figure(figure)
        project._figures[project._figures.index(model)] = _stable_share_groups(model)

    for view in _checked_views(views, model.id):
        project._add_view(model.id, view)
    datasets = {dataset.id: dataset for dataset in project.datasets}
    try:
        package = project.figure_document(model.id, held=[dataset_id for dataset_id in datasets
                                                         if dataset_id not in shared])
    except ValueError as error:
        raise FigurePackageError(str(error)) from None
    recordings = {item.id: datasets[item.id].spec for item in package.datasets}
    # What a report reading it would refuse, refused before the preview is drawn.
    try:
        check_figures({model.id: package}, recordings)
    except LimelightError as error:
        raise FigurePackageError(str(error)) from None
    if kind == "folder":
        recordings = _durable(recordings, package, target)
    png = _render_preview(project, model.id, context)
    with _figure_errors():
        return pfig.write(target, package, list(recordings.values()), preview_png=png, map_files=project._map_files(),
                          overwrite=overwrite)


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


def _render_preview(project: Any, figure_id: str, context: FigureContext | None) -> bytes:
    """The PNG preview, drawn as `LL pdf` draws the figure, whether it was
    built or captured: the project written to a scratch folder and read back."""
    from .app import CSS_PIXELS_PER_INCH, LimelightRuntime, figure_aspect, figure_width_px
    from .figure_render import static_figure_view
    from .pdf_export import printed_page
    from .reader import open_limelight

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
        spec = runtime.figures[figure_id].figure
        page = printed_page(runtime)
        width = figure_width_px(spec, page.content_width_px, CSS_PIXELS_PER_INCH)
        height = int(width * figure_aspect(spec))
        if spec.table is not None:
            figure = _table_preview_figure(runtime, spec.table, width)
        else:
            figure = static_figure_view(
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


def _table_preview_figure(runtime: Any, table_spec: pfig.Table, width: int) -> Any:
    """A table figure's first table, with the cells `LL pdf` sets, drawn as a matplotlib table."""
    from matplotlib.figure import Figure

    from .app import (
        CSS_PIXELS_PER_INCH,
        table_view_header_styles,
    )

    preview = runtime.table_view_preview(table_spec)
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
    bold = "bold" in table_view_header_styles(table_spec)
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


def _checked_views(views: Sequence[FigureViewBuilder], figure_id: str) -> list[pfig.View]:
    """The views a package holds, pfig's model: those given, each of the
    figure and with an id of its own. With none given, the package holds one
    plain view with the figure's id, which a story places as `@figure(figure-id)`."""
    package_views = []
    for view in views:
        if not isinstance(view, FigureViewBuilder):
            raise TypeError(f"a figure package's views are fig.view(id=...), not {type(view).__name__}")
        if view.id is None:
            raise ValueError("a view written into a figure package needs an id, to be named in the story: "
                             "view(id=...)")
        if view.figure_id != figure_id:
            raise ValueError(f"view {view.id!r} is of figure {view.figure_id!r}, not of {figure_id!r}")
        if any(other.id == view.id for other in package_views):
            raise ValueError(f"two views are both called {view.id!r}")
        package_views.append(view.build())
    return package_views


# --- reading ----------------------------------------------------------------


def read_figure_package(path: str | os.PathLike[str]) -> pfig.OpenedPackage:
    """The figure package at `path`, read and checked by `pfig.open`: its
    document, its held recordings (`held`, by id) and what is drawn from
    them. A zip is read from a scratch folder, which `close()` removes; its
    held recordings read their files from there until then."""
    with _figure_errors():
        return pfig.open(path)


def add_figure_package(project: Any, path: str | os.PathLike[str]) -> pfig.Figure:
    """See `LimelightProject.add_figure_package`. Whatever about the package
    keeps it out of the project is a FigurePackageError."""
    opened = read_figure_package(path)
    package = opened.package
    figure_id = package.figure.id
    if any(figure.id == figure_id for figure in project.figures):
        raise FigurePackageError(f"{path}: this project already has a figure {figure_id!r}")
    view_ids = {view.id for view in project.figure_views}
    for view in package.views:
        if view.id in view_ids:
            raise FigurePackageError(f"{path}: this project already has a figure view {view.id!r}")
    for dataset in package.datasets:
        if isinstance(dataset, pfig.ReferencedDataset):
            if dataset.id not in project._datasets:
                raise FigurePackageError(f"{path}: the figure plots dataset {dataset.id!r}: add it first, with "
                                 "project.add_dataset(...)")
        elif dataset.id in project._datasets:
            raise FigurePackageError(
                f"{path}: this project already has a dataset {dataset.id!r}. Data two figures share is a "
                "dataset each figure plots from (read_dataset) and the report adds; otherwise give "
                "each figure a dataset_id of its own"
            )
    recordings = {**opened.held, **{dataset_id: dataset.spec for dataset_id, dataset in project._datasets.items()
                                    if dataset_id not in opened.held}}
    try:
        pfig.check(package, list(recordings.values()))
    except pfig.Error as error:
        raise FigurePackageError(f"{path}: {error}") from None
    for parameter in package.parameters:
        existing = next((item for item in project.control_parameters if item.id == parameter.id), None)
        if existing is not None and existing != parameter:
            raise FigurePackageError(
                f"{path}: the figure uses control parameter {parameter.id!r} ({parameter.label!r}), but this "
                f"project has a different one under that id ({existing.label!r}); declare it once, in a module "
                "the figure script and the report both import"
            )

    for parameter in package.parameters:
        project._add_parameter(parameter)
    for dataset in package.datasets:
        if isinstance(dataset, pfig.HeldDataset):
            project.add_dataset(Dataset(opened.held[dataset.id]))
    # The package's figure, views and parameters, as they are: the project
    # holds pfig's model, and writes it back as this document.
    project._add_figure_model(package.figure, opened.map_files)
    for view in package.views:
        project._add_view(figure_id, view)
    # A zip's held recordings read their files from its scratch folder, which
    # lives as long as the package is open: as long as the project.
    project._opened_figure_packages.append(opened)
    return package.figure


__all__ = [
    "FigurePackageError",
    "add_figure_package",
    "read_figure_package",
    "write_figure_package",
]
