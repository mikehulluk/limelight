from __future__ import annotations

import base64
import csv
import hashlib
import io
import math
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from threading import RLock
from time import perf_counter
from typing import Any, Callable, Sequence

import numpy as np
import seriessource as ss

from .geometry import (  # re-exported: the page's numbers live in one place
    DEFAULT_BLOCK_GAP_MM,
    DEFAULT_FIGURE_GAP_MM,
    DEFAULT_HEADING_GAP_AFTER_MM,
    DEFAULT_HEADING_GAP_BEFORE_MM,
    DEFAULT_PAGE_HEIGHT_MM,
    DEFAULT_PAGE_MARGIN_MM,
    DEFAULT_PAGE_WIDTH_MM,
    MM_PER_INCH,
)
from . import refs
from .datasets import (
    MAX_ARTIST_ROWS,
    TableData,
    _blank,
    column_cells,
    column_coordinates,
    python_values,
    read_table,
    table_of,
    table_rows,
)
from .logging_config import configure_logging
from .reader import LimelightError, LimelightPackage, open_limelight
from .semantic import (
    axis_categories,
    axis_data_type_kind,
    control_parameter_data_type_kind,
    control_parameter_data_type_payload,
    control_parameter_default_min_max,
    optional_field,
    validate_manifest_semantics,
)
from .story_markdown import (
    CAPTION_LABEL_CLASS,
    figure_caption_markup,
    numbered_story_items,
    story_image_references,
    unknown_story_figure_views,
)
from .settings import load_settings
from .story_syntax import CodeToken, parse_code_tokens
from .typography import (
    FigureText,
    ResolvedFont,
    ResolvedSyntaxStyle,
    SyntaxStyle,
    TextStyle,
    Typography,
    font_face_css,
    resolve_fonts,
    resolve_syntax_style,
    syntax_overrides_from_settings,
    typography_from_story,
)

logger = logging.getLogger(__name__)
timing_logger = logging.getLogger("limelight.timing")


# The desktop app and the pdf command need Qt, which is the `gui` extra so
# that a library-only install (a server building packages, say) stays small.
GUI_MISSING_MESSAGE = (
    "The Limelight desktop app and PDF export need PySide6, which is the `gui` extra: "
    'install with `pip install "limelight-app[gui]"` (or `pip install -e ".[gui]"` from a checkout).'
)


def _syntax_overrides() -> tuple[SyntaxStyle, ...]:
    """The settings file's syntax styles; a file that cannot be read is reported and set aside."""

    try:
        return syntax_overrides_from_settings(load_settings())
    except (LimelightError, ValueError) as error:
        logger.warning("Ignoring the syntax styles in limelight-setting.json: %s", error)
        return ()


def run_app(path: str | None = None, *, debug_timing: bool = False, dbg_server_port: int | None = None) -> None:
    log_path = configure_logging()
    logger.info("Starting Limelight app for %s; log file is %s", path, log_path)
    try:
        from .qt_app import prompt_for_package_path, run_qt_app
    except ImportError as error:
        logger.exception("Could not import Limelight Qt application dependencies")
        raise LimelightError(GUI_MISSING_MESSAGE) from error

    if path is None:
        # Launching from a desktop shortcut passes no package, so ask for one.
        path = prompt_for_package_path()
        if path is None:
            logger.info("No package selected; exiting")
            return

    logger.debug("Opening Limelight package %s", path)
    package = open_limelight(path)
    try:
        logger.debug("Reading manifest for %s", package.path)
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets(manifest))
        logger.info("Launching Limelight Qt app for %s", package.path)
        # The debug server implies --debug-timing: otherwise /timing has nothing to serve.
        run_qt_app(
            package,
            manifest,
            debug_timing=debug_timing or dbg_server_port is not None,
            dbg_server_port=dbg_server_port,
        )
    finally:
        logger.debug("Closing Limelight package %s", package.path)
        package.close()


class TimingProbe:
    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled

    def start(self) -> float:
        return perf_counter()

    def log(self, label: str, start_time: float, fields: Sequence[tuple[str, object]] = ()) -> None:
        if not self.enabled:
            return

        elapsed_ms = (perf_counter() - start_time) * 1000.0
        field_text = " ".join(f"{name}={value}" for name, value in fields)
        suffix = f" {field_text}" if field_text else ""
        timing_logger.info("%s elapsed_ms=%.3f%s", label, elapsed_ms, suffix)


@dataclass(frozen=True)
class PlotSeries:
    label: str
    points: list[tuple[float, float]]
    sizes: list[float] | None = None
    size_label: str | None = None
    colors: list[Any] | None = None
    color_kind: str | None = None
    color_label: str | None = None
    # How x was made: from the table's index, the axis kind it is in
    # (`lightspeed.axis_kind`: days since 1970 for "utc" and "dates"); None
    # for a column's values (dates as day ordinals, see column_coordinates).
    x_kind: str | None = None


def _category_or_none(value: Any) -> str | None:
    """A value on a discrete axis as its category, or None when it is missing."""
    return None if value is None or value == "" else str(value)


class CategoryError(LimelightError):
    """A value drawn on a discrete axis is not one of the categories it declares."""


class CategoryAxis:
    """The categories of one discrete axis, numbered 0, 1, 2... in order.

    One is shared by every artist on the axes, so a category has the same
    place whichever artist draws it. An axis that declares its categories
    fixes them, and a value outside them is an error; otherwise a category
    is numbered when it first appears.
    """

    def __init__(self, axis_spec: dict[str, Any]) -> None:
        declared = axis_categories(axis_spec)
        self.axis_id: str = axis_spec["id"]
        self.categories: list[str] = list(declared) if declared is not None else []
        self.fixed = declared is not None
        self._index = {category: index for index, category in enumerate(self.categories)}

    @classmethod
    def for_axis(cls, axis_spec: dict[str, Any]) -> "CategoryAxis | None":
        return cls(axis_spec) if axis_data_type_kind(axis_spec) == "discrete" else None

    def coordinate(self, value: Any) -> float | None:
        if value is None or value == "":
            return None
        category = str(value)
        index = self._index.get(category)
        if index is None:
            if self.fixed:
                raise CategoryError(
                    f"Value {category!r} is not one of the categories of discrete axis {self.axis_id!r}: {self.categories!r}"
                )
            index = self._index[category] = len(self.categories)
            self.categories.append(category)
        return float(index)

    def label(self, coordinate: float) -> str | None:
        index = round(coordinate)
        return self.categories[index] if 0 <= index < len(self.categories) else None


@dataclass(frozen=True)
class TablePreview:
    title: str
    columns: list[str]
    rows: list[list[str]]
    total_rows: int
    truncated: bool
    column_kinds: list[str]
    # What each column is headed with: its label and unit where the source
    # declares them, else its name. `columns` stays the names, which is what
    # a ColumnFormat or a column filter refers to.
    headers: list[str] = field(default_factory=list)
    # Why there are no rows, when the source's data is at a URL and has not
    # been downloaded; None otherwise.
    unavailable: str | None = None


_NUMERIC_DTYPES = {"integer", "natural", "double"}


def _column_header(column: ss.Column) -> str:
    """A column as a table heads it: its label (else name) and unit."""
    header = column.label or column.name
    return f"{header} ({column.unit})" if column.unit else header


def index_cells(spec: ss.RecordingSpec, table: ss.Table, count: int, *, first: int = 0) -> list[Any]:
    """The index of rows `first` to `first + count` of a table with a regular
    index (or none), as a table shows it: positions, numbers, elapsed time
    in its unit, moments as ISO 8601 text, periods as theirs."""
    from seriessource.timeindex import Period, parse_period

    out: list[Any] = []
    with spec.open() as recording:
        for part in recording.table(table.name).parts():
            start, end = part.positions
            begin, stop = max(first, start), min(first + count, end)
            if begin >= stop:
                continue
            rows = range(begin - start, stop - start)
            at = part.index
            if at.kind == "none":
                out.extend(at.first + row for row in rows)
            elif at.kind == "regularInt":
                out.extend(int(at.first + row * at.step) for row in rows)
            elif at.kind == "regularFloat":
                out.extend(float(at.first + row * at.step) for row in rows)
            elif at.kind == "regularTime" and at.clock:
                out.extend(_moment_text(at.first + row * at.step) for row in rows)
            elif at.kind == "regularTime":
                unit = table.index.start.split()[-1] if table.index.start else "s"
                scale = _seconds_in(unit)
                out.extend(float((at.first + row * at.step) / scale) for row in rows)
            else:  # regularCalendar
                period = parse_period(at.first, "a period")
                out.extend(str(Period(period.kind, period.ordinal + row * at.step)) for row in rows)
    return out


def _seconds_in(unit: str) -> Any:
    from seriessource.timeindex import SECONDS

    return SECONDS[unit]


def _moment_text(seconds: Any) -> str:
    """A moment (a Fraction of a second since 1970) as ISO 8601 UTC text."""
    whole = int(seconds // 1)
    nanoseconds = int((seconds - whole) * 1_000_000_000)
    text = datetime.fromtimestamp(whole, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    if nanoseconds:
        text += f".{nanoseconds:09d}".rstrip("0")
    return text + "Z"


def _blanked(spec: ss.RecordingSpec, part: Any, name: str, start: int, end: int) -> Any:
    """Rows start:end of a part's column, a row whose status is not valid made no value."""
    values = part.arrays[name].read_range(start, end)
    codes = part.status[name].read_range(start, end) if name in part.status else None
    if codes is None:
        return values
    valid = [code.code for code in spec.status_codes or () if code.meaning == "valid"]
    return _blank(values, ~np.isin(codes, valid))


def _with_status_labels(cells: list[Any], status: Any, spec: ss.RecordingSpec) -> list[Any]:
    """An absent row shows why (its status code's label); a skipped one is
    empty, as no value was expected."""
    if status is None:
        return cells
    labels = {code.code: code.label for code in spec.status_codes or () if code.meaning == "absent"}
    if not labels:
        return cells
    return [labels.get(int(code), cell) for cell, code in zip(cells, status)]


def _format_cell(value: Any, format_spec: str | None = None) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if format_spec:
        try:
            return format(value, format_spec)
        except (ValueError, TypeError):
            return str(value)
    return str(value)


def _column_kind(values: Sequence[Any]) -> str:
    for value in values:
        if value is not None:
            is_numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
            return "numeric" if is_numeric else "text"
    return "text"


def _normalize_columns_filter(column: str | Sequence[str] | None) -> list[str] | None:
    if column is None:
        return None
    if isinstance(column, str):
        return [column]
    return list(column)


def table_view_column_formats(table_view_spec: dict[str, Any] | None) -> dict[str, str]:
    if table_view_spec is None:
        return {}
    return {
        column_format["column"]: format_spec
        for column_format in table_view_spec.get("columnFormats", [])
        if (format_spec := column_format.get("format")) is not None
    }


DEFAULT_TABLE_ROW_LIMIT = 2000


def table_view_row_limit(table_view_spec: dict[str, Any] | None) -> int:
    if table_view_spec is None:
        return DEFAULT_TABLE_ROW_LIMIT
    row_limit = optional_field(table_view_spec, "rowLimit")
    return DEFAULT_TABLE_ROW_LIMIT if row_limit is None else int(row_limit)


def table_view_column_width(table_view_spec: dict[str, Any] | None, column_name: str) -> tuple[str, float | None]:
    """A column's width as ("auto", None), ("mm", millimetres) or ("share", share)."""

    if table_view_spec is not None:
        for column_format in table_view_spec.get("columnFormats", []):
            if column_format["column"] == column_name:
                width = optional_field(column_format, "width")
                if isinstance(width, dict) and "widthMm" in width:
                    return ("mm", float(width["widthMm"]))
                if isinstance(width, dict) and "widthShare" in width:
                    return ("share", float(width["widthShare"]))
                break
    return ("auto", None)


def table_view_column_alignment(
    table_view_spec: dict[str, Any] | None, preview: TablePreview, column_index: int
) -> str:
    column_name = preview.columns[column_index]
    if table_view_spec is not None:
        for column_format in table_view_spec.get("columnFormats", []):
            if column_format["column"] == column_name:
                alignment = column_format.get("alignment")
                if alignment is not None:
                    return alignment
                break
    return "Right" if preview.column_kinds[column_index] == "numeric" else "Left"


def table_view_header_styles(table_view_spec: dict[str, Any] | None) -> set[str]:
    if table_view_spec is None:
        return set()
    return set(table_view_spec.get("headerStyle", []))


def table_view_cell_styles(
    table_view_spec: dict[str, Any] | None, row_index: int, column_index: int
) -> set[str]:
    if table_view_spec is None:
        return set()
    styles: set[str] = set()
    for rule in table_view_spec.get("cellStyles", []):
        selector = rule["selector"]
        row_match = selector.get("row") is None or selector["row"] == row_index
        column_match = selector.get("column") is None or selector["column"] == column_index
        if row_match and column_match:
            styles.update(rule["styles"])
    return styles


_EXPORT_BLOCK_ROWS = 1_000_000
_CSV_SIZE_ESTIMATE_SAMPLE_ROWS = 200


# The story's type is the document's `typography` block (see typography.py):
# sizes are in points, the page prints at those points, and on screen a
# point is 4/3 of a CSS pixel. CSS_PIXELS_PER_INCH is what makes it so: it is
# the resolution a figure is laid out at, so that a label drawn at the body's
# points comes out as the story's pixels and a plot reads as part of the page
# rather than as something pasted into it.
CSS_PIXELS_PER_INCH = 96.0


def mm_to_px(millimetres: float, dots_per_inch: float) -> int:
    return int(round(millimetres / MM_PER_INCH * dots_per_inch))


@dataclass(frozen=True)
class PageGeometry:
    """The page a story is laid out on, as the runtime sees it.

    ``width_mm`` of None means the page fills whatever it is shown in;
    ``height_mm`` of None means it runs as long as its content. Both are the
    whole page, with the margins inside them: ``margin_lr_mm`` either side of
    the column, ``margin_tb_mm`` above and below it.
    """

    width_mm: float | None
    height_mm: float | None
    margin_lr_mm: float
    margin_tb_mm: float

    @property
    def content_width_mm(self) -> float | None:
        """The text column: the page less its side margins."""

        if self.width_mm is None:
            return None
        return max(0.0, self.width_mm - 2 * self.margin_lr_mm)

    def content_width_px(self, dots_per_inch: float) -> int | None:
        width_mm = self.content_width_mm
        if width_mm is None:
            return None
        return mm_to_px(width_mm, dots_per_inch)

    def margin_lr_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.margin_lr_mm, dots_per_inch)

    def margin_tb_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.margin_tb_mm, dots_per_inch)


def _page_geometry_from_story(story: dict[str, Any]) -> PageGeometry:
    page = optional_field(story, "page")
    if page is None:
        return PageGeometry(
            width_mm=DEFAULT_PAGE_WIDTH_MM,
            height_mm=DEFAULT_PAGE_HEIGHT_MM,
            margin_lr_mm=DEFAULT_PAGE_MARGIN_MM,
            margin_tb_mm=DEFAULT_PAGE_MARGIN_MM,
        )

    if "marginLR" in page:
        margin_lr_mm = float(page["marginLR"])
        margin_tb_mm = float(page["marginTB"])
    else:
        # A page written before the margin was split had one `margin` for
        # all four sides.
        margin_lr_mm = margin_tb_mm = float(page["margin"])

    # dhall-to-json renders a union alternative as its payload, or as the
    # alternative's own name when it carries none - the same shape
    # StoryFormat.markdown arrives in. So a measurement is a number and the
    # absence of one is a string.
    return PageGeometry(
        width_mm=_millimetres_or_none(page["width"]),
        height_mm=_millimetres_or_none(page["height"]),
        margin_lr_mm=margin_lr_mm,
        margin_tb_mm=margin_tb_mm,
    )


@dataclass(frozen=True)
class StorySpacing:
    """The vertical rhythm of the column: how far apart its blocks sit.

    Each gap is the whole distance between the two blocks it separates. All
    in millimetres, like the page, so the story keeps the same spacing on
    screen as on paper and zoom scales it with everything else.
    """

    block_gap_mm: float
    figure_gap_mm: float
    heading_gap_before_mm: float
    heading_gap_after_mm: float

    def block_gap_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.block_gap_mm, dots_per_inch)

    def figure_gap_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.figure_gap_mm, dots_per_inch)


def _story_spacing_from_story(story: dict[str, Any]) -> StorySpacing:
    spacing = optional_field(story, "spacing")
    if spacing is None:
        return StorySpacing(
            block_gap_mm=DEFAULT_BLOCK_GAP_MM,
            figure_gap_mm=DEFAULT_FIGURE_GAP_MM,
            heading_gap_before_mm=DEFAULT_HEADING_GAP_BEFORE_MM,
            heading_gap_after_mm=DEFAULT_HEADING_GAP_AFTER_MM,
        )

    return StorySpacing(
        block_gap_mm=float(spacing["blockGap"]),
        figure_gap_mm=float(spacing["figureGap"]),
        heading_gap_before_mm=float(spacing["headingGapBefore"]),
        heading_gap_after_mm=float(spacing["headingGapAfter"]),
    )


def figure_spec_label(figure_spec: dict[str, Any]) -> str:
    """The word a figure spec is numbered under: tables have their own count."""

    return "Table" if figure_spec.get("tableViewSpecs") else "Figure"


def figure_view_caption_markup(figure_spec: dict[str, Any], number: int | None, *, label_style: str = "") -> str:
    """The caption under a figure view: its number, then its caption.

    A view with no caption is captioned with its title instead, so the number
    a cross-reference points at is always printed somewhere a reader can see.
    """

    return figure_caption_markup(
        number,
        figure_spec.get("caption") or figure_spec["title"],
        label_style=label_style,
        label=figure_spec_label(figure_spec),
    )


# Story images are sized to fit rather than filled to the column: a small
# diagram should stay small. Rich text cannot honour this rule, so the
# fallback PDF writer drops it.
STORY_IMAGE_CSS = """img.limelight-story-image {
  display: block;
  max-width: 100%;
  height: auto;
}"""

# A figure is a box in the column, centred, and its caption hangs from its
# left edge no wider than it is. A story image's figure shrinks to the image,
# and the caption is kept from widening it: with no width of its own it adds
# nothing to the box, and the minimum then stretches it to whatever the image
# made the box. A width the author wrote is the figure's, not the image's -
# a percentage has to mean a share of the column, which a box shrunk to its
# image cannot give it - and the image fills the figure. A figure view fills
# the column, so its caption does too.
STORY_FIGURE_CSS = """figure.limelight-figure, figure.limelight-story-figure {
  margin-left: auto;
  margin-right: auto;
  text-align: left;
}
figure.limelight-story-figure {
  width: fit-content;
  max-width: 100%;
}
figure.limelight-sized-figure > img.limelight-story-image {
  width: 100%;
}
figure.limelight-story-figure > figcaption {
  width: 0;
  min-width: 100%;
}
figcaption {
  margin-top: 0.4em;
  color: #3c4043;
}"""

# The blocks of prose that `blockGap` separates. Headings and figures have
# gaps of their own.
_PROSE_BLOCK_SELECTOR = "p, ul, ol, pre, blockquote, table, hr, .math-display"
_HEADING_SELECTOR = "h1, h2, h3, h4, h5, h6"
_FIGURE_SELECTOR = "figure.limelight-figure, figure.limelight-story-figure"


def story_typography_css(typography: Typography, fonts: dict[str, ResolvedFont]) -> str:
    """The stylesheet rules that set a story's text, shared by the story panel and the PDF.

    Each kind of text is a rule of its own, so nothing is left to inherit
    from the platform: every face is named, every size is in points. The
    ``@font-face`` rules first, so the names resolve to the document's own
    files rather than to whatever the reader's machine has under them.
    """

    styles = typography.styles()

    def rule(selector: str, style: TextStyle, **extra: Any) -> str:
        line_height = extra.pop("line_height", None)
        declarations = style.css(fonts, line_height=line_height)
        return f"{selector} {{\n  {declarations}\n}}"

    return "\n".join(
        [
            font_face_css(fonts),
            rule("body", styles["body"], line_height=typography.line_height),
            rule("h1", styles["heading1"]),
            rule("h2", styles["heading2"]),
            rule("h3, h4, h5, h6", styles["heading3"]),
            rule("code, pre", styles["code"]),
            rule("figcaption", styles["caption"]),
            rule(f".{CAPTION_LABEL_CLASS}", styles["captionLabel"]),
            rule("p.limelight-figure-heading", styles["tableHeading"]),
            rule("table.limelight-table", styles["tableCell"]),
            rule("table.limelight-table thead th", styles["tableHeader"]),
            rule(".limelight-table-note, .limelight-notice", styles["tableNote"]),
            # MathJax sizes its output from the text around it:
            f".math {{\n  font-size: {typography.maths_scale * 100:g}%;\n}}",
        ]
    )


def story_rhythm_css(spacing: StorySpacing) -> str:
    """The stylesheet rules that space a story's blocks apart.

    Shared by the story panel and the PDF, so the two agree. Every block
    carries its gap as both a top and a bottom margin; adjacent margins
    collapse to the larger, which is exactly "the gap between a paragraph
    and the heading after it is the heading's gap". Only the vertical
    margins are set: a figure centres itself with the horizontal ones.
    """

    return f"""{_PROSE_BLOCK_SELECTOR} {{
  margin-top: {spacing.block_gap_mm:g}mm;
  margin-bottom: {spacing.block_gap_mm:g}mm;
}}
{_HEADING_SELECTOR} {{
  margin-top: {spacing.heading_gap_before_mm:g}mm;
  margin-bottom: {spacing.heading_gap_after_mm:g}mm;
}}
{_FIGURE_SELECTOR} {{
  margin-top: {spacing.figure_gap_mm:g}mm;
  margin-bottom: {spacing.figure_gap_mm:g}mm;
}}
body > :first-child {{
  margin-top: 0;
}}
body > :last-child {{
  margin-bottom: 0;
}}"""


def story_run_edge_css(spacing: StorySpacing) -> str:
    """Rules for a run of prose that is one widget among several.

    On screen the story is a column of widgets a ``blockGap`` apart, with
    each run of prose a document of its own, so a run's outer margins are
    zeroed by ``story_rhythm_css`` and the widget gap stands in for them. A
    heading or figure at a run's edge wants more than that, and gets the
    difference back here.
    """

    heading_extra = max(0.0, spacing.heading_gap_before_mm - spacing.block_gap_mm)
    figure_extra = max(0.0, spacing.figure_gap_mm - spacing.block_gap_mm)
    heading_first = ", ".join(f"body > {tag}:first-child" for tag in _HEADING_SELECTOR.split(", "))
    figure_first = ", ".join(f"body > {tag}:first-child" for tag in _FIGURE_SELECTOR.split(", "))
    figure_last = ", ".join(f"body > {tag}:last-child" for tag in _FIGURE_SELECTOR.split(", "))
    return f"""{heading_first} {{
  margin-top: {heading_extra:g}mm;
}}
{figure_first} {{
  margin-top: {figure_extra:g}mm;
}}
{figure_last} {{
  margin-bottom: {figure_extra:g}mm;
}}"""


def _millimetres_or_none(value: Any) -> float | None:
    return None if isinstance(value, str) else float(value)


@dataclass(frozen=True)
class StorySection:
    id: str
    title: str
    level: int
    block_index: int


FIGURE_DIRECTIVE_PATTERN = re.compile(r"^\s*@figure\(([^)]+)\)\s*$")
HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


class LimelightRuntime:
    def __init__(
        self,
        package: LimelightPackage,
        manifest: dict[str, Any],
        *,
        debug_timing: bool = False,
    ) -> None:
        self.package = package
        self.manifest = manifest
        self.timing = TimingProbe(debug_timing)
        # Debug mode: the app shows what it is doing on top of the document -
        # the large-series badge (raw samples or ~N samples/bucket) on each
        # axes, and each static figure's render time under it. Toggled from
        # View > Debug Mode and from a figure window's toolbar; one flag, so
        # every window agrees.
        self.debug_ui = False
        self.control_parameters = {item["id"]: item for item in manifest["controlParameters"]}
        self.control_parameter_values = {
            control_parameter_id: self._default_control_parameter_value(control_parameter)
            for control_parameter_id, control_parameter in self.control_parameters.items()
            if control_parameter_id
        }
        # The datasets, seriessource RecordingSpecs by id: every spec is made
        # when the package opens; values are read when first drawn.
        self.datasets: dict[str, ss.RecordingSpec] = package.datasets(manifest)
        manifest_figure_specs = manifest["figures"]
        self.figure_specs = {item["id"]: item for item in manifest_figure_specs}
        self.figures = self.figure_specs
        self.figure_views = {item["id"]: item for item in manifest["figureViews"]}
        self.figure_spec_order = [
            figure_spec["id"]
            for figure_spec in manifest_figure_specs
        ]
        self.figure_order = self.figure_spec_order
        self.figure_spec_indices = {
            figure_spec_id: index
            for index, figure_spec_id in enumerate(self.figure_spec_order, start=1)
        }
        self.figure_indices = self.figure_spec_indices

        story = manifest["story"]
        self.story_path = story["documentPath"]
        self.story_format = story["format"]
        if self.story_format != "markdown":
            raise LimelightError(f"Unsupported story format {self.story_format!r}")
        # What the document asks for, and what it is being shown at. The two
        # differ when a reader changes the page from the View menu; the
        # declared one is kept so it can be restored.
        self.declared_page_geometry = _page_geometry_from_story(story)
        self.page_geometry = self.declared_page_geometry
        self.story_spacing = _story_spacing_from_story(story)
        self.typography = typography_from_story(story)
        # The reader's own syntax styles, which win over the document's name by name.
        self.syntax_overrides: tuple[SyntaxStyle, ...] = _syntax_overrides()
        self.fonts: dict[str, ResolvedFont] = resolve_fonts(manifest, package)
        self._figure_text: FigureText | None = None
        self.story_markdown = package.read_text(self.story_path)
        self.story_blocks, self.story_sections = parse_story_markdown(self.story_markdown)
        self.story_figure_view_ids = [
            block["figureView"]
            for block in self.story_blocks
            if _is_story_figure_block(block)
        ]
        problem = unknown_story_figure_views(self.story_markdown, self.figure_views, self.figure_specs)
        if problem is not None:
            raise LimelightError(f"Story document {self.story_path!r}: {problem}")

        # Every "Figure N." and "Table N." is worked out here, from the story,
        # in the order a reader meets each view and image; the manifest stores
        # none of them. Tables are counted on their own.
        table_spec_ids = {spec_id for spec_id, spec in self.figure_specs.items() if spec.get("tableViewSpecs")}
        self._figure_view_numbers: dict[str, int] = {}
        self._image_numbers: dict[str, int] = {}
        for item in numbered_story_items(
            self.story_markdown,
            is_table=lambda view_id: (self.figure_views.get(view_id) or {}).get("ref") in table_spec_ids,
        ):
            numbers = self._figure_view_numbers if item.kind == "figureView" else self._image_numbers
            numbers.setdefault(item.key, item.number)

        # Packages built before assets existed have no such key at all.
        self.image_assets = {asset["id"]: asset for asset in (manifest.get("assets") or [])}
        # Labelled code blocks' tokens, read when a block first asks for them.
        self.code_tokens_assets = {entry["id"]: entry for entry in (manifest.get("codeTokens") or [])}
        self._code_tokens: dict[str, list[CodeToken] | None] = {}
        self.image_assets_by_path = {
            asset["path"]: asset for asset in self.image_assets.values()
        }
        for reference in story_image_references(self.story_markdown):
            if reference.src not in self.image_assets_by_path:
                raise LimelightError(
                    f"Story document {self.story_path!r} references image {reference.src!r}, "
                    "which is not a declared asset"
                )
        # Story images are read from the package and base64 encoded on demand,
        # from the markdown render worker, so the cache needs a lock like the
        # others here.
        self._image_data_urls: dict[str, str] = {}
        self._image_data_urls_lock = RLock()
        # Columns read, by (dataset id, columns, with x): read once each.
        self._tables: dict[tuple[str, tuple[str, ...], bool], TableData] = {}
        self._tables_lock = RLock()
        # Called as (dataset_id, column, rows_done, rows) while a large
        # series' pyramids are being built, from whichever thread is building
        # them; the GUI sets this to show the build's progress.
        self.cache_progress: Callable[[str, str, int, int], None] | None = None

    def urls(self) -> list[tuple[str, ss.Url]]:
        """Every `url` file a dataset reads, with the dataset's id, once each."""
        return [(dataset_id, url) for dataset_id, spec in self.datasets.items() for url in spec.urls()]

    def dataset(self, dataset_id: str) -> ss.RecordingSpec:
        spec = self.datasets.get(dataset_id)
        if spec is None:
            raise KeyError(f"Unknown dataset {dataset_id!r}")
        return spec

    def _default_control_parameter_value(self, control_parameter: dict[str, Any]) -> str | float | None:
        data_type = control_parameter["dataType"]
        kind = control_parameter_data_type_kind(control_parameter)
        data_type_payload = control_parameter_data_type_payload(control_parameter)
        if kind == "discrete":
            discrete = data_type_payload
            default = discrete.get("default")
            if default is not None:
                return default
            options = discrete["options"]
            if not options:
                raise LimelightError(f"Discrete control parameter {control_parameter['id']!r} has no options")
            return options[0]["value"]

        if kind == "integer":
            default, minimum, _ = control_parameter_default_min_max(data_type_payload, kind)
            if default is not None:
                return int(default)
            return minimum

        if kind == "float":
            default, minimum, _ = control_parameter_default_min_max(data_type_payload, kind)
            if default is not None:
                return _to_float(default)
            return _to_float(minimum)

        if kind == "time":
            default, minimum, _ = control_parameter_default_min_max(data_type_payload, kind)
            if default is not None:
                return default
            return minimum

        raise TypeError(f"Unknown ControlParameterDataType payload for {control_parameter['id']!r}: {data_type!r}")

    def close(self) -> None:
        self.package.close()

    def control_parameter_value(self, control_parameter_id: str) -> str | float | None:
        return self.control_parameter_values.get(control_parameter_id)

    def set_control_parameter_value(self, control_parameter_id: str, value: str | float) -> bool:
        control_parameter = self.control_parameters.get(control_parameter_id)
        if control_parameter is None:
            raise KeyError(f"Unknown control parameter {control_parameter_id!r}")

        normalized_value: str | float
        data_type = control_parameter["dataType"]
        kind = control_parameter_data_type_kind(control_parameter)
        data_type_payload = control_parameter_data_type_payload(control_parameter)
        if kind == "discrete":
            text_value = str(value)
            allowed = {str(option["value"]) for option in data_type_payload["options"]}
            if text_value not in allowed:
                raise ValueError(f"{text_value!r} is not a valid value for control parameter {control_parameter_id!r}")
            normalized_value = text_value
        elif kind == "integer":
            if isinstance(value, bool):
                raise ValueError(f"{value!r} is not a valid integer for control parameter {control_parameter_id!r}")
            integer_value = int(value)
            self._validate_control_parameter_bounds(control_parameter_id, integer_value, data_type_payload, kind)
            normalized_value = integer_value
        elif kind == "float":
            float_value = _to_float(value)
            if float_value is None:
                raise ValueError(f"{value!r} is not a valid float for control parameter {control_parameter_id!r}")
            self._validate_control_parameter_bounds(control_parameter_id, float_value, data_type_payload, kind)
            normalized_value = float_value
        elif kind == "time":
            text_value = str(value)
            self._validate_control_parameter_bounds(control_parameter_id, text_value, data_type_payload, kind)
            normalized_value = text_value
        else:
            raise TypeError(f"Unknown ControlParameterDataType payload for {control_parameter_id!r}: {data_type!r}")

        if self.control_parameter_values.get(control_parameter_id) == normalized_value:
            return False
        self.control_parameter_values[control_parameter_id] = normalized_value
        return True

    def _validate_control_parameter_bounds(
        self,
        control_parameter_id: str,
        value: int | float | str,
        control_parameter_data: dict[str, Any],
        kind: str,
    ) -> None:
        _, minimum, maximum = control_parameter_default_min_max(control_parameter_data, kind)
        if minimum is not None and value < minimum:
            raise ValueError(f"{value!r} is below min {minimum!r} for control parameter {control_parameter_id!r}")
        if maximum is not None and value > maximum:
            raise ValueError(f"{value!r} is above max {maximum!r} for control parameter {control_parameter_id!r}")

    def artist_visible(self, artist: dict[str, Any]) -> bool:
        visible_when = artist.get("visibleWhen")
        if visible_when is None:
            return True
        control_parameter_id = visible_when.get("controlParameter")
        expected_value = visible_when.get("value")
        if control_parameter_id is None:
            return True
        return self.control_parameter_values.get(control_parameter_id) == expected_value

    @property
    def project_title(self) -> str:
        return self.manifest["project"]["title"]

    @property
    def document_version(self) -> str | None:
        return self.manifest["project"].get("documentVersion")

    @property
    def manifest_sha8(self) -> str:
        return hashlib.sha256(self.package.manifest_text().encode("utf-8")).hexdigest()[:8]

    def table(self, dataset_id: str, columns: Sequence[str], *, x: bool = False, what: str = "") -> TableData:
        """Columns of one table of a dataset, read whole (at most
        `MAX_ARTIST_ROWS` rows), with its index's x when asked; read once."""
        key = (dataset_id, tuple(columns), x)
        with self._tables_lock:
            found = self._tables.get(key)
            if found is None:
                start_time = self.timing.start()
                try:
                    found = read_table(self.dataset(dataset_id), columns, x=x, max_rows=MAX_ARTIST_ROWS, what=what)
                except ss.NotDownloaded:
                    raise
                except ss.Error as error:
                    # Shown in the figure's place: say which dataset.
                    raise LimelightError(f"{dataset_id}: {error}") from error
                self._tables[key] = found
                self.timing.log("data.read", start_time, [("dataset", dataset_id), ("rows", found.rows)])
            return found

    def rows_for_source(self, source_id: str) -> list[dict[str, Any]]:
        """The rows of a dataset's first table, each a dict of its columns'
        values (`column_cells`): an adapter over `table`."""
        spec = self.dataset(source_id)
        table = spec.tables[0]
        names = table.columns.names()
        data = self.table(source_id, names)
        cells = [column_cells(data.values[name], table.columns[name]) for name in names]
        return [dict(zip(names, row)) for row in zip(*cells)]

    def table_preview(
        self,
        source_id: str,
        column: str | Sequence[str] | None,
        *,
        limit: int = 2000,
        column_formats: dict[str, str] | None = None,
    ) -> TablePreview:
        """The first `limit` rows of a dataset's columns (all of its first
        table's, or `column`), for a table view. A regular index is shown as
        an `index` column. A `url` file not downloaded leaves it without
        rows, saying why (`unavailable`)."""
        spec = self.dataset(source_id)
        columns_filter = _normalize_columns_filter(column)
        if columns_filter is not None and len(columns_filter) == 1:
            title = f"{source_id}['{columns_filter[0]}']"
        else:
            title = spec.title or source_id
        names = columns_filter if columns_filter is not None else spec.tables[0].columns.names()
        table = table_of(spec, names)
        schemas = [table.columns[name] for name in names]
        with_index = columns_filter is None and (table.index.regular or isinstance(table.index, ss.NoIndex))
        unavailable: str | None = None
        try:
            data = read_table(spec, names, limit=limit)
            total_rows = table_rows(spec, table)
        except ss.NotDownloaded as error:
            data, total_rows, unavailable = None, 0, str(error)
        rows: list[list[Any]] = []
        if data is not None:
            cells = [_with_status_labels(column_cells(data.values[name], schema), data.status[name], spec)
                     for name, schema in zip(names, schemas)]
            if with_index:
                cells.insert(0, index_cells(spec, table, data.rows))
            rows = [list(row) for row in zip(*cells)]
        columns = ["index", *names] if with_index else list(names)
        kinds = (["numeric"] if with_index else []) + [
            "numeric" if schema.dtype in _NUMERIC_DTYPES else "text" for schema in schemas
        ]
        headers = (["index"] if with_index else []) + [_column_header(schema) for schema in schemas]
        column_formats = column_formats or {}
        return TablePreview(
            title=title,
            columns=columns,
            rows=[[_format_cell(value, column_formats.get(columns[index])) for index, value in enumerate(row)] for row in rows],
            total_rows=total_rows,
            truncated=total_rows > len(rows),
            column_kinds=kinds,
            headers=headers,
            unavailable=unavailable,
        )

    def estimate_table_csv_size_bytes(self, source_id: str, column: str | None) -> int:
        preview = self.table_preview(source_id, column, limit=_CSV_SIZE_ESTIMATE_SAMPLE_ROWS)

        header_buffer = io.StringIO()
        csv.writer(header_buffer).writerow(preview.columns)
        header_bytes = len(header_buffer.getvalue().encode("utf-8"))
        if not preview.rows:
            return header_bytes

        sample_buffer = io.StringIO()
        sample_writer = csv.writer(sample_buffer)
        for row in preview.rows:
            sample_writer.writerow(row)
        average_row_bytes = len(sample_buffer.getvalue().encode("utf-8")) / len(preview.rows)
        return header_bytes + int(average_row_bytes * preview.total_rows)

    def export_table_csv(self, source_id: str, column: str | None, dest_path: str) -> None:
        """Writes a dataset's first table (or one column) as a CSV, a block of
        rows at a time; a regular index is its first column."""
        spec = self.dataset(source_id)
        names = [column] if column is not None else spec.tables[0].columns.names()
        table = table_of(spec, names)
        with_index = column is None and (table.index.regular or isinstance(table.index, ss.NoIndex))
        with open(dest_path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["index", *names] if with_index else names)
            done = 0
            with spec.open() as recording:
                for part in recording.table(table.name).parts():
                    for start in range(0, part.row_count, _EXPORT_BLOCK_ROWS):
                        end = min(start + _EXPORT_BLOCK_ROWS, part.row_count)
                        cells = [column_cells(_blanked(spec, part, name, start, end), table.columns[name]) for name in names]
                        if with_index:
                            cells.insert(0, index_cells(spec, table, end - start, first=done))
                        for row in zip(*cells):
                            writer.writerow([_format_cell(value) for value in row])
                        done += end - start

    def plot_series(
        self,
        artist: dict[str, Any],
        *,
        x_categories: CategoryAxis | None = None,
        y_categories: CategoryAxis | None = None,
    ) -> PlotSeries:
        """The points an artist draws, its columns read from one table. On a
        discrete axis, given its `CategoryAxis`, each value becomes its
        category's number. A line breaks (a point of NaNs) where the table's
        part does not join the one before."""
        start_time = self.timing.start()
        kind = refs.artist_kind(artist)
        y_table, y_column = refs.parse_column_ref(artist["y"])
        x_ref = artist["x"] if kind in ("scatter", "stem") else artist.get("xOverride")
        size_ref = artist.get("sizeBy")
        color_ref = artist.get("colorBy")
        named = [ref for ref in (x_ref, size_ref, color_ref) if ref is not None]
        for ref in named:
            if refs.parse_column_ref(ref)[0] != y_table:
                raise LimelightError(f"artist {artist.get('id')!r} pairs columns of datasets {y_table!r} and "
                                     f"{refs.parse_column_ref(ref)[0]!r}; the columns one artist draws are in one table")
        columns = [y_column, *(refs.parse_column_ref(ref)[1] for ref in named)]
        data = self.table(y_table, columns, x=x_ref is None, what=f"artist {artist.get('id')!r}: ")
        spec_table = data.table

        def cells(name: str) -> list[Any]:
            return column_cells(data.values[name], spec_table.columns[name])

        # On a discrete axis a value stays text until its point is known to
        # be drawn, so a row left out never numbers (or refuses) a category:
        if y_categories is not None:
            y_values = [_category_or_none(value) for value in cells(y_column)]
        else:
            y_values = column_coordinates(data.values[y_column])

        x_kind: str | None = None
        if x_ref is not None:
            x_column = refs.parse_column_ref(x_ref)[1]
            raw_x_values: list[Any] = cells(x_column)
            x_numbers = column_coordinates(data.values[x_column])
        else:
            x_kind = data.kind
            assert data.x is not None
            if data.x.dtype.kind in "fiuM":
                x_numbers = column_coordinates(data.x) if data.x.dtype.kind == "M" else [
                    value if math.isfinite(value) else None for value in data.x.astype(float).tolist()
                ]
                raw_x_values = list(x_numbers)
            else:
                raw_x_values = python_values(data.x)
                x_numbers = column_coordinates(data.x)
            if x_kind == "number" and isinstance(spec_table.index, ss.IrregularArray):
                x_kind = None  # the column's own values, placed as any column is
        if x_categories is not None:
            x_values = [_category_or_none(value) for value in raw_x_values]
        else:
            x_values = x_numbers

        size_values: list[float | None] | None = None
        size_label: str | None = None
        if size_ref is not None:
            size_column = refs.parse_column_ref(size_ref)[1]
            size_values = column_coordinates(data.values[size_column])
            size_label = size_column

        color_values: list[Any | None] | None = None
        color_kind: str | None = None
        color_label: str | None = None
        if color_ref is not None:
            color_column = refs.parse_column_ref(color_ref)[1]
            raw_color_values = cells(color_column)
            color_label = artist.get("colorLabel") if artist.get("colorLabel") is not None else color_column
            if spec_table.columns[color_column].dtype in _NUMERIC_DTYPES:
                color_kind = "continuous"
                color_values = column_coordinates(data.values[color_column])
            else:
                color_kind = "categorical"
                color_values = [str(value) if value is not None else None for value in raw_color_values]

        breaks = set(data.breaks) if kind == "line" else set()
        points = []
        sizes = [] if size_values is not None else None
        colors = [] if color_values is not None else None
        for index in range(data.rows):
            x = x_values[index]
            y = y_values[index]
            if index in breaks and points:
                points.append((math.nan, math.nan))
            if x is not None and y is not None:
                if x_categories is not None:
                    x = x_categories.coordinate(x)
                if y_categories is not None:
                    y = y_categories.coordinate(y)
                points.append((x, y))
                if sizes is not None:
                    sizes.append(size_values[index] or 24.0)
                if colors is not None:
                    colors.append(color_values[index])
        series = PlotSeries(
            label=artist.get("label") or y_column,
            points=points,
            sizes=sizes,
            size_label=size_label,
            colors=colors,
            color_kind=color_kind,
            color_label=color_label,
            x_kind=x_kind,
        )
        self.timing.log(
            "data.plot_series",
            start_time,
            [
                ("source", y_table),
                ("y", y_column),
                ("points", len(points)),
            ],
        )
        return series

    def figure_spec_index(self, figure_spec_id: str) -> int | None:
        return self.figure_spec_indices.get(figure_spec_id)

    def figure_index(self, figure_id: str) -> int | None:
        return self.figure_spec_index(figure_id)

    def image_number(self, src: str) -> int | None:
        """The figure number of a story image, if it has one.

        An image written inline within a sentence is not a figure and is not
        numbered.
        """

        if src not in self.image_assets_by_path:
            return None
        return self._image_numbers.get(src)

    def image_anchor(self, src: str) -> str | None:
        """The id a cross-reference link navigates to for a story image."""

        asset = self.image_assets_by_path.get(src)
        return asset["id"] if asset is not None else None

    def image_display_width(self, src: str) -> str | None:
        """The CSS width an asset asks to be drawn at, if it asks for one.

        A width written at the reference in the story overrides this; the
        renderer decides that, since only it sees both.
        """

        asset = self.image_assets_by_path.get(src)
        if asset is None:
            return None

        width = optional_field(asset, "displayWidth")
        if width is None:
            return None
        suffix = "mm" if width["unit"] == "millimetres" else "%"
        return f"{width['value']}{suffix}"

    def image_bytes(self, src: str) -> bytes | None:
        """A packaged image's file, or None if it is not declared.

        Only a declared asset can be read, so this, rather than a path, decides
        what a story can reach.
        """

        asset = self.image_assets_by_path.get(src)
        if asset is None:
            return None
        return self.package.read_bytes(asset["path"])

    def image_data_url(self, src: str) -> str | None:
        """A packaged image as a ``data:`` URI, or None if it is not declared.

        The story panel has no usable base URL, so its images are inlined. It
        also means this method, rather than a base URL, decides what a package
        can reach.
        """

        asset = self.image_assets_by_path.get(src)
        if asset is None:
            return None

        with self._image_data_urls_lock:
            cached = self._image_data_urls.get(src)
            if cached is not None:
                return cached

        media_type = "image/png" if asset["format"] == "png" else "image/jpeg"
        encoded = base64.b64encode(self.package.read_bytes(asset["path"])).decode("ascii")
        data_url = f"data:{media_type};base64,{encoded}"
        with self._image_data_urls_lock:
            self._image_data_urls[src] = data_url
        return data_url

    def figure_view_number(self, figure_view: dict[str, Any]) -> int | None:
        """The number printed for one figure view: its place among the figures,
        or the tables, as the story shows them. None for a view the story never shows.

        A package written before numbers were worked out here may still carry
        `storyNumber` or `index`; they are ignored, so it is numbered like any other.
        """

        return self._figure_view_numbers.get(figure_view["id"])

    def figure_view_heading(self, figure_spec_id: str, *, index: int | None = None) -> str:
        """How one figure is titled, with its number when it has one.

        A FigureSpec on its own has no number. Numbers belong to the story
        sequence, and a spec can be rendered by several figure views at several
        different numbers, so falling back to the spec's position in the
        manifest would print a second, unrelated "Figure N" for the same plot -
        which is exactly what the Figures tab used to show.
        """

        figure_spec = self.figure_specs[figure_spec_id]
        title = figure_spec["title"]
        if index is None:
            return title
        return f"{figure_spec_label(figure_spec)} {index}. {title}"

    def figure_heading(self, figure_id: str) -> str:
        return self.figure_view_heading(figure_id)

    def code_tokens(self, code_id: str) -> list[CodeToken] | None:
        """A code block's labelled tokens; None, set plain, when they are not declared or not readable."""

        if code_id not in self._code_tokens:
            entry = self.code_tokens_assets.get(code_id)
            tokens = None
            if entry is None:
                logger.warning("The story names code tokens %r, which the package does not declare", code_id)
            else:
                try:
                    tokens = parse_code_tokens(self.package.read_bytes(entry["path"]), f"CodeTokens {code_id!r}")
                except (OSError, ValueError) as error:
                    logger.warning("Setting code block %r plain: %s", code_id, error)
            self._code_tokens[code_id] = tokens
        return self._code_tokens[code_id]

    def syntax_style(self, label: str) -> ResolvedSyntaxStyle:
        """How a token labelled ``label`` is set: the reader's overrides, then the document's styles."""

        return resolve_syntax_style(label, self.syntax_overrides, self.typography.syntax)

    def figure_text(self) -> FigureText:
        """The document's typography as the figure renderer takes it, made once."""

        if self._figure_text is None:
            self._figure_text = FigureText.from_typography(self.typography, self.fonts)
        return self._figure_text

    def figure_view_caption_markup(self, figure_spec_id: str, *, index: int | None = None) -> str:
        """What is written under one figure view, as ``figure_view_caption_markup`` makes it.

        The label's style travels inline: this markup goes to a widget with
        no stylesheet to reach the label's class.
        """

        return figure_view_caption_markup(
            self.figure_specs[figure_spec_id],
            index,
            label_style=self.typography.caption_label.inline_css(self.fonts),
        )

    def figure_views_for_spec(self, figure_spec_id: str) -> list[dict[str, Any]]:
        """Every figure view rendering one spec, in the order a reader meets them.

        Views the story never shows have no number and come last.
        """

        views = [
            figure_view
            for figure_view in self.figure_views.values()
            if figure_view["ref"] == figure_spec_id
        ]
        return sorted(
            views,
            key=lambda view: (
                self.figure_view_number(view) is None,
                self.figure_view_number(view) or 0,
            ),
        )

    def figure_view_by_id(self, figure_view_id: str) -> dict[str, Any]:
        figure_view = self.figure_views.get(figure_view_id)
        if figure_view is None:
            raise LimelightError(f"Unknown FigureView {figure_view_id!r}")
        return figure_view


def parse_story_markdown(markdown: str) -> tuple[list[Any], list[StorySection]]:
    blocks: list[Any] = []
    sections: list[StorySection] = []
    text_lines: list[str] = []

    def flush_text() -> None:
        nonlocal text_lines
        text = "\n".join(text_lines).strip()
        if text:
            blocks.append({"markdown": text})
        text_lines = []

    for line in markdown.splitlines():
        figure_match = FIGURE_DIRECTIVE_PATTERN.match(line)
        if figure_match is not None:
            flush_text()
            blocks.append({"figureView": figure_match.group(1).strip()})
            continue

        heading_match = HEADING_PATTERN.match(line)
        if heading_match is not None:
            flush_text()
            heading_text = heading_match.group(2).strip()
            section_id = _story_section_id(heading_text, len(sections))
            sections.append(
                StorySection(
                    id=section_id,
                    title=heading_text,
                    level=len(heading_match.group(1)),
                    block_index=len(blocks),
                )
            )
        text_lines.append(line)

    flush_text()
    return blocks, sections


def _story_section_id(title: str, index: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if not slug:
        slug = "section"
    return f"{slug}-{index}"


def _is_story_figure_block(block: Any) -> bool:
    return isinstance(block, dict) and "figureView" in block


# A single panel renders at this height:width; each further stacked panel adds
# a little less than a whole one, since the panels share one x-axis strip.
FIGURE_PANEL_ASPECT = 0.58
FIGURE_EXTRA_PANEL_ASPECT = 0.47


def figure_aspect(figure_spec: dict[str, Any] | None) -> float:
    """Height as a fraction of width for a figure.

    The figure's own `size.aspect` when it gives one; otherwise from how many
    panels it stacks.
    """
    if figure_spec is None:
        return FIGURE_PANEL_ASPECT
    size = optional_field(figure_spec, "size") or {}
    aspect = optional_field(size, "aspect")
    if aspect is not None:
        return float(aspect)
    panels = sum(1 for spec in figure_spec["axesSpecs"] if optional_field(spec, "frame") is None)
    return FIGURE_PANEL_ASPECT + FIGURE_EXTRA_PANEL_ASPECT * max(0, panels - 1)


def figure_width_px(figure_spec: dict[str, Any] | None, column_px: int, dots_per_inch: float) -> int:
    """The pixels a figure is drawn across, within a column `column_px` wide.

    `size.width` in millimetres is a physical width, resolved at the
    resolution the column is laid out at; in percent it is of the column.
    Neither exceeds the column; without one the figure fills it.
    """
    if figure_spec is None:
        return column_px
    size = optional_field(figure_spec, "size") or {}
    width = optional_field(size, "width")
    if width is None:
        return column_px
    if width["unit"] == "millimetres":
        pixels = mm_to_px(float(width["value"]), dots_per_inch)
    else:
        pixels = int(round(column_px * float(width["value"]) / 100.0))
    return max(1, min(column_px, pixels))


def figure_controls(figure_spec: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": form_spec["id"],
            "title": form_spec.get("title"),
            "caption": form_spec.get("caption"),
            "controls": form_spec["controls"],
        }
        for form_spec in figure_spec["formSpecs"]
    ]


def axis_label(axis_binding: dict[str, Any]) -> str:
    label = axis_binding.get("label") or ""
    data_type = axis_binding["dataType"]
    unit = data_type.get("unit") if isinstance(data_type, dict) else None
    return f"{label} ({unit})" if unit else label


def axis_scale(axis_binding: dict[str, Any]) -> str:
    data_type = axis_binding["dataType"]
    if not isinstance(data_type, dict):
        return "Linear"
    return data_type.get("scale", "Linear")


def _to_float(value: Any) -> float | None:
    if value in {None, ""}:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return result


def _to_plot_coordinate(value: Any) -> float | None:
    result = _to_float(value)
    if result is not None:
        return result
    if not isinstance(value, str):
        return None
    try:
        return float(date.fromisoformat(value).toordinal())
    except ValueError:
        try:
            return float(datetime.fromisoformat(value.replace("Z", "+00:00")).date().toordinal())
        except ValueError:
            return None
