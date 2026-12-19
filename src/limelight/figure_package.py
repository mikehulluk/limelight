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

- writing: the figure, captured or built, is made pfig's model as a report
  would add it (`to_figure`); its document (`writer.figure_document`) is
  written by `pfig.write`, with a preview drawn here from the model and its
  recordings, as `LL pdf` draws it;
- reading: `pfig.open` (which checks the package and its held data), then
  `LimelightProject.add_document`, which checks it against the project's
  datasets for those the figure refers to and holds the package's figure,
  views and parameters as they are.

A zip (`.pfig`) holds copies of every file its datasets read. A folder
(`.pfigf`) names its datasets' files where they are, so the files the
writer API and capture wrote to limelight's scratch folder (removed when
the process ends) are first saved beside it, in `<name>-data/`.

Writing the same figure twice writes the same bytes: pfig's JSON and zip
are deterministic, and the preview has no matplotlib metadata.
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
from pathlib import Path
from typing import Any, Iterator

import pfig
import seriessource as ss

from . import writer as _writer
from .datasets import Dataset, _in_scratch, save_dataset
from .package_io import PackageError
from .errors import LimelightError
from .semantic import check_figures
from .writer import FigureContext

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


def write_figure_package(
    figure: Any,
    path: str | os.PathLike[str],
    *,
    context: FigureContext | None = None,
) -> Path:
    """Write `figure`, captured (`CapturingFigure`) or built (`Figure`), as
    the figure package `path`, replacing what is there; return `path`. See
    `CapturingFigure.write_pfig` and `Figure.write_pfig`.

    It holds the figure's own datasets and refers to those it draws from a
    file (`read_dataset`), which the report adds. A zip holds every file its
    datasets read; a folder names them where they are (the files the writer
    API and capture wrote are saved first, in `<name>-data/` beside it).
    pfig checks everything against the data before anything is written.
    """

    target = Path(path)
    with _figure_errors():
        kind = pfig.package_kind(target)
    parts = figure.to_figure()
    datasets: dict[str, Dataset] = {}
    for dataset in (*parts.shared, *parts.datasets):
        known = datasets.setdefault(dataset.id, dataset)
        if known is not dataset and known.data_sha256 != dataset.data_sha256:
            raise FigurePackageError(f"figure {parts.figure.id!r} draws two different datasets both called "
                                     f"{dataset.id!r}")
    parameters = {parameter.id: parameter for parameter in parts.parameters}
    held = [dataset.id for dataset in parts.datasets if dataset.id not in {shared.id for shared in parts.shared}]
    try:
        package = _writer.figure_document(parts, parameters, datasets, held=held)
    except LimelightError as error:
        raise FigurePackageError(str(error)) from None
    recordings = {item.id: datasets[item.id].spec for item in package.datasets}
    # What a report reading it would refuse, refused before the preview is drawn.
    try:
        check_figures({package.figure.id: package}, recordings)
    except LimelightError as error:
        raise FigurePackageError(str(error)) from None
    if kind == "folder":
        recordings = _durable(recordings, package, target)
    png = _render_preview(package, recordings, parts.files, context)
    with _figure_errors():
        return pfig.write(target, package, list(recordings.values()), preview_png=png, map_files=dict(parts.files),
                          overwrite=True)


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


def _render_preview(package: pfig.FigurePackage, recordings: dict[str, ss.RecordingSpec],
                    files: dict[str, bytes], context: FigureContext | None) -> bytes:
    """The PNG preview, drawn as `LL pdf` draws the figure, whether it was
    built or captured, from its document and recordings."""
    from .app import CSS_PIXELS_PER_INCH, LimelightRuntime, figure_aspect, figure_width_px
    from .figure_render import static_figure_view
    from .pdf_export import printed_page

    context = context if context is not None else FigureContext()
    figure_id = package.figure.id
    runtime = LimelightRuntime.from_parts({figure_id: package}, recordings, page=context.page,
                                          typography=context.typography, files=files)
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
    # A zip's held recordings read their files from its scratch folder,
    # which lives as long as the package is open: as long as the recordings.
    held = [Dataset(spec, keep_alive=opened) for spec in opened.held.values()]
    try:
        return project.add_document(opened.package, held, opened.map_files)
    except ValueError as error:
        raise FigurePackageError(f"{path}: {error}") from None


__all__ = [
    "FigurePackageError",
    "add_figure_package",
    "read_figure_package",
    "write_figure_package",
]
