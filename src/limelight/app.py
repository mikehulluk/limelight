from __future__ import annotations

import base64
import csv
import hashlib
import io
import math
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from threading import RLock
from time import perf_counter
from typing import Any, Callable, Sequence

import h5py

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
from .hdf_sources import hdf_file_path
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
from .remote_files import RemoteFile, RemoteFileNotDownloaded, download, remote_file_of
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
        validate_manifest_semantics(manifest)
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


def _source_array_schemas(source: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each declared array's ArraySchema, by name."""

    if "yArrays" in source:
        return {entry["schema"]["name"]: entry["schema"] for entry in source["yArrays"]}
    return {array["name"]: array for array in source.get("schema") or []}


def _typed_cell(value: Any, array_schema: dict[str, Any] | None) -> Any:
    """A CSV cell as the value its array's dtype says it is.

    CSV cells are read as text, and a format spec such as ",.2f" means nothing
    to a string, so numbers are made numbers before they are formatted. A cell
    that does not parse is shown as it is.
    """

    if array_schema is None or not isinstance(value, str):
        return value
    if value == "":
        return None
    try:
        match array_schema["dtype"]:
            case "integer" | "natural":
                return int(value)
            case "double":
                return float(value)
    except ValueError:
        return value
    return value


def _column_header(name: str, array_schema: dict[str, Any] | None) -> str:
    if array_schema is None:
        return name
    header = optional_field(array_schema, "label") or name
    unit = optional_field(array_schema, "unit")
    return f"{header} ({unit})" if unit else header


def _is_regular_index(index: Any) -> bool:
    if index == "noIndex":
        return True
    return isinstance(index, dict) and (
        "intOrigin" in index or "floatOrigin" in index or "timeStepNom" in index or "calendarStep" in index
    )


def _format_cell(value: Any, format_spec: str | None = None) -> str:
    if value is None:
        return ""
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


_HDF_EXPORT_BLOCK_SIZE = 1_000_000
_CSV_SIZE_ESTIMATE_SAMPLE_ROWS = 200


def _hdf_array_slice(dataset: Any, entry: dict[str, Any], start: int, end: int) -> Any:
    """Rows start:end of a yArrays entry: the 1-D dataset, or its `column` of a 2-D one."""
    column = entry.get("column")
    if column is None:
        return dataset[start:end]
    return dataset[start:end, column]


UNKNOWN_STATUS_LABEL = "Unknown status"


def _hdf_cells(handle: Any, source: dict[str, Any], entry: dict[str, Any], start: int, end: int, *, labels: bool) -> list[Any]:
    """Rows start:end of a yArrays entry as cells, read through its status if it has one.

    A valid sample is its value; a skipped one is an empty cell; a missing
    one is its code's label when `labels` (a table a reader looks at), and
    empty otherwise (a CSV, whose numeric columns stay numeric).
    """
    values = _hdf_array_slice(handle[entry["dataset"]], entry, start, end).tolist()
    status = entry.get("status")
    if not status:
        return values
    codes = _hdf_array_slice(handle[status["dataset"]], status, start, end).tolist()
    meanings = {int(code["code"]): (code["meaning"], code["label"]) for code in source.get("statusCodes") or []}
    cells: list[Any] = []
    for value, code in zip(values, codes):
        meaning, label = meanings.get(int(code), ("absent", UNKNOWN_STATUS_LABEL))
        if meaning == "valid":
            cells.append(value)
        elif meaning == "absent" and labels:
            cells.append(label)
        else:
            cells.append(None)
    return cells


def _regular_index_value_at(index: Any, row_index: int) -> Any:
    if index == "noIndex":
        return row_index
    if "intOrigin" in index:
        return index["intOrigin"] + row_index * index["intStep"]
    if "floatOrigin" in index:
        return index["floatOrigin"] + row_index * index["floatStep"]
    if "timeStepNom" in index:
        # Exported in the index's own unit, from its origin: elapsed time for a
        # relative index, time since the epoch for an absolute one. (The axis
        # the app draws is a different coordinate space - see refs.time_axis_affine.)
        nom = index["timeStepNom"]
        denom = index["timeStepDenom"]
        time_origin = index["timeOrigin"]
        offset = 0.0
        if time_origin != "relative":
            offset = refs._epoch_offset_ns(time_origin) / refs._UNIT_NS[index["timeStepUnit"]]
        return offset + row_index * nom / denom
    if "calendarStep" in index:
        return index["startOrdinal"] + row_index * index["calendarStep"]
    raise ValueError(f"Unknown regular Index payload {index!r}")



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
    # The gap below a figure, where it differs from the one above.
    figure_gap_after_mm: float | None = None

    def block_gap_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.block_gap_mm, dots_per_inch)

    def figure_gap_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.figure_gap_mm, dots_per_inch)

    def figure_gap_after_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.effective_figure_gap_after_mm, dots_per_inch)

    @property
    def effective_figure_gap_after_mm(self) -> float:
        return self.figure_gap_mm if self.figure_gap_after_mm is None else self.figure_gap_after_mm


@dataclass(frozen=True)
class StoryFigureEntry:
    """One line of the table of figures."""

    label: str
    number: int
    caption: str
    anchor: str

    @property
    def text(self) -> str:
        return f"{self.label} {self.number}. {self.caption}"


def _story_spacing_from_story(story: dict[str, Any]) -> StorySpacing:
    spacing = optional_field(story, "spacing")
    if spacing is None:
        return StorySpacing(
            block_gap_mm=DEFAULT_BLOCK_GAP_MM,
            figure_gap_mm=DEFAULT_FIGURE_GAP_MM,
            heading_gap_before_mm=DEFAULT_HEADING_GAP_BEFORE_MM,
            heading_gap_after_mm=DEFAULT_HEADING_GAP_AFTER_MM,
        )

    figure_gap_after = optional_field(spacing, "figureGapAfter")
    return StorySpacing(
        block_gap_mm=float(spacing["blockGap"]),
        figure_gap_mm=float(spacing["figureGap"]),
        heading_gap_before_mm=float(spacing["headingGapBefore"]),
        heading_gap_after_mm=float(spacing["headingGapAfter"]),
        figure_gap_after_mm=None if figure_gap_after is None else float(figure_gap_after),
    )


def figure_spec_label(figure_spec: dict[str, Any]) -> str:
    """The word a figure spec is numbered under: tables have their own count."""

    return "Table" if figure_spec.get("tableViewSpecs") else "Figure"


def figure_list_caption(figure_spec: dict[str, Any]) -> str:
    """What the table of figures calls a figure."""

    return (
        optional_field(figure_spec, "listCaption") or optional_field(figure_spec, "caption") or figure_spec["title"]
    )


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
  margin-bottom: {spacing.effective_figure_gap_after_mm:g}mm;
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
    figure_extra_after = max(0.0, spacing.effective_figure_gap_after_mm - spacing.block_gap_mm)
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
  margin-bottom: {figure_extra_after:g}mm;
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
        self.sources = {item["id"]: item for item in manifest["sources"]}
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
        front_matter = optional_field(manifest["project"], "frontMatter")
        self.show_cover_page = front_matter is not None and front_matter["coverPage"]
        self.show_table_of_contents = front_matter is not None and front_matter["tableOfContents"]
        self.show_table_of_figures = front_matter is not None and front_matter["tableOfFigures"]
        self.cover_label = None if front_matter is None else optional_field(front_matter, "coverLabel")
        self.cover_date = None if front_matter is None else optional_field(front_matter, "coverDate")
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
        self.story_figure_entries = self._figure_entries(table_spec_ids)
        # Story images are read from the package and base64 encoded on demand,
        # from the markdown render worker, so the cache needs a lock like the
        # others here.
        self._image_data_urls: dict[str, str] = {}
        self._image_data_urls_lock = RLock()
        self._source_rows: dict[str, list[dict[str, str]]] = {}
        self._source_rows_lock = RLock()
        self._largeseries_caches: dict[str, Any] = {}
        self._largeseries_caches_lock = RLock()
        # Called as (source_id, column, samples_done, source_length) while a
        # large-series cache is being built, from whichever thread is building
        # it; the GUI sets this to show the build's progress.
        self.cache_progress: Callable[[str, str, int, int], None] | None = None
        # Asked whether a remote hdf file that is not downloaded yet may be
        # fetched now. None (the app's way) fetches nothing here: the window
        # asks the reader up front, and a file they declined stays missing.
        self.allow_download: Callable[[RemoteFile], bool] | None = None
        self._download_lock = RLock()

    def remote_files(self) -> list[tuple[dict[str, Any], RemoteFile]]:
        """Every hdf source held at a URL, with the file it names."""
        return [
            (source, remote)
            for source in self.manifest["sources"]
            if (remote := remote_file_of(source)) is not None
        ]

    def hdf_path(self, source: dict[str, Any]) -> Path:
        """Where an hdf source's file is, downloading it first if `allow_download` lets it."""
        remote = remote_file_of(source)
        if remote is not None and remote.cached_path() is None and self.allow_download is not None:
            with self._download_lock:
                if remote.cached_path() is None and self.allow_download(remote):
                    download(remote)
        return hdf_file_path(self.package, source)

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
        from .largeseries_bridge import close_runtime_caches

        close_runtime_caches(self)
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

    def rows_for_source(self, source_id: str) -> list[dict[str, str]]:
        with self._source_rows_lock:
            if source_id not in self._source_rows:
                start_time = self.timing.start()
                source = self.sources.get(source_id)
                if source is None:
                    raise KeyError(f"Unknown source {source_id!r}")
                self._source_rows[source_id] = self.package.read_csv(source["path"])
                self.timing.log(
                    "data.read_csv",
                    start_time,
                    [
                        ("source", source_id),
                        ("rows", len(self._source_rows[source_id])),
                    ],
                )
            return self._source_rows[source_id]

    def table_preview(
        self,
        source_id: str,
        column: str | Sequence[str] | None,
        *,
        limit: int = 2000,
        column_formats: dict[str, str] | None = None,
    ) -> TablePreview:
        source = self.sources.get(source_id)
        if source is None:
            raise KeyError(f"Unknown source {source_id!r}")

        columns_filter = _normalize_columns_filter(column)
        if columns_filter is not None and len(columns_filter) == 1:
            title = f"{source_id}['{columns_filter[0]}']"
        else:
            title = optional_field(source, "title") or source_id
        unavailable: str | None = None
        if "yArrays" in source:
            try:
                columns, rows, total_rows = self._hdf_table_rows(source, columns_filter, limit)
            except RemoteFileNotDownloaded as error:
                columns = columns_filter or [entry["schema"]["name"] for entry in source["yArrays"]]
                rows, total_rows, unavailable = [], 0, str(error)
        else:
            columns, rows, total_rows = self._csv_table_rows(source, columns_filter, limit)

        array_schemas = _source_array_schemas(source)
        column_schemas = [array_schemas.get(name) for name in columns]
        rows = [[_typed_cell(value, column_schemas[index]) for index, value in enumerate(row)] for row in rows]

        column_formats = column_formats or {}
        column_kinds = [
            _column_kind([row[index] for row in rows])
            if column_schemas[index] is None
            else ("numeric" if column_schemas[index]["dtype"] in _NUMERIC_DTYPES else "text")
            for index in range(len(columns))
        ]

        return TablePreview(
            title=title,
            columns=columns,
            rows=[
                [_format_cell(value, column_formats.get(columns[index])) for index, value in enumerate(row)]
                for row in rows
            ],
            total_rows=total_rows,
            truncated=total_rows > len(rows),
            column_kinds=column_kinds,
            headers=[_column_header(name, column_schemas[index]) for index, name in enumerate(columns)],
            unavailable=unavailable,
        )

    def _csv_table_rows(
        self, source: dict[str, Any], columns_filter: list[str] | None, limit: int
    ) -> tuple[list[str], list[list[Any]], int]:
        rows = self.rows_for_source(source["id"])
        if columns_filter is not None:
            table_rows = [[row.get(name) for name in columns_filter] for row in rows[:limit]]
            return list(columns_filter), table_rows, len(rows)

        columns = [array["name"] for array in source.get("schema") or []]
        limited_rows = rows[:limit]
        table_rows = [[row.get(name) for name in columns] for row in limited_rows]
        if _is_regular_index(source["index"]):
            index_values = refs.resolve_index_x(source["index"], limited_rows, len(limited_rows))
            columns = ["index", *columns]
            table_rows = [[index_value, *row] for index_value, row in zip(index_values, table_rows)]
        return columns, table_rows, len(rows)

    def _hdf_table_rows(
        self, source: dict[str, Any], columns_filter: list[str] | None, limit: int
    ) -> tuple[list[str], list[list[Any]], int]:
        y_arrays = source["yArrays"]
        if columns_filter is not None:
            by_name = {entry["schema"]["name"]: entry for entry in y_arrays}
            entries = []
            for name in columns_filter:
                entry = by_name.get(name)
                if entry is None:
                    raise KeyError(f"Unknown yArrays column {name!r} in source {source['id']!r}")
                entries.append(entry)
        else:
            entries = y_arrays

        hdf5_path = self.hdf_path(source)
        columns = [entry["schema"]["name"] for entry in entries]
        total_rows = 0
        columns_data: list[list[Any]] = []
        with h5py.File(hdf5_path, "r") as handle:
            for entry in entries:
                dataset = handle[entry["dataset"]]
                total_rows = max(total_rows, dataset.shape[0])
                columns_data.append(_hdf_cells(handle, source, entry, 0, limit, labels=True))

        row_count = min(limit, total_rows)
        table_rows = [
            [columns_data[column_index][row_index] for column_index in range(len(columns))]
            for row_index in range(row_count)
        ]
        if columns_filter is None and _is_regular_index(source["index"]):
            index_values = refs.resolve_index_x(source["index"], None, row_count)
            columns = ["index", *columns]
            table_rows = [[index_value, *row] for index_value, row in zip(index_values, table_rows)]
        return columns, table_rows, total_rows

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
        source = self.sources.get(source_id)
        if source is None:
            raise KeyError(f"Unknown source {source_id!r}")

        with open(dest_path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            if "yArrays" in source:
                self._export_hdf_table_csv(writer, source, column)
            else:
                self._export_csv_table_csv(writer, source, column)

    def _export_csv_table_csv(self, writer: Any, source: dict[str, Any], column: str | None) -> None:
        rows = self.rows_for_source(source["id"])
        if column is not None:
            writer.writerow([column])
            for row in rows:
                writer.writerow([_format_cell(row.get(column))])
            return

        columns = [array["name"] for array in source.get("schema") or []]
        if _is_regular_index(source["index"]):
            index_values = refs.resolve_index_x(source["index"], rows, len(rows))
            writer.writerow(["index", *columns])
            for index_value, row in zip(index_values, rows):
                writer.writerow([_format_cell(index_value), *(_format_cell(row.get(name)) for name in columns)])
            return

        writer.writerow(columns)
        for row in rows:
            writer.writerow([_format_cell(row.get(name)) for name in columns])

    def _export_hdf_table_csv(self, writer: Any, source: dict[str, Any], column: str | None) -> None:
        y_arrays = source["yArrays"]
        if column is not None:
            entries = [entry for entry in y_arrays if entry["schema"]["name"] == column]
            if not entries:
                raise KeyError(f"Unknown yArrays column {column!r} in source {source['id']!r}")
        else:
            entries = y_arrays

        columns = [entry["schema"]["name"] for entry in entries]
        include_index = column is None and _is_regular_index(source["index"])
        header = ["index", *columns] if include_index else columns
        writer.writerow(header)

        hdf5_path = self.hdf_path(source)
        with h5py.File(hdf5_path, "r") as handle:
            datasets = [handle[entry["dataset"]] for entry in entries]
            total_rows = max((dataset.shape[0] for dataset in datasets), default=0)
            for start in range(0, total_rows, _HDF_EXPORT_BLOCK_SIZE):
                end = min(start + _HDF_EXPORT_BLOCK_SIZE, total_rows)
                block_columns = [
                    _hdf_cells(handle, source, entry, start, end, labels=False) for entry in entries
                ]
                for offset in range(end - start):
                    row = [column_values[offset] for column_values in block_columns]
                    if include_index:
                        row = [_regular_index_value_at(source["index"], start + offset), *row]
                    writer.writerow([_format_cell(value) for value in row])

    def plot_series(
        self,
        artist: dict[str, Any],
        *,
        x_categories: CategoryAxis | None = None,
        y_categories: CategoryAxis | None = None,
    ) -> PlotSeries:
        """The points an artist draws. On a discrete axis, given its
        `CategoryAxis`, each value becomes its category's number."""
        start_time = self.timing.start()
        kind = refs.artist_kind(artist)
        y_table, y_column = refs.parse_column_ref(artist["y"])
        y_rows = self.rows_for_source(y_table)
        # On a discrete axis a value stays text until its point is known to
        # be drawn, so a row left out never numbers (or refuses) a category:
        if y_categories is not None:
            y_values = [_category_or_none(row.get(y_column)) for row in y_rows]
        else:
            y_values = [_to_float(row.get(y_column)) for row in y_rows]

        x_override = artist.get("xOverride")
        if kind in ("scatter", "stem"):
            x_table, x_column = refs.parse_column_ref(artist["x"])
            x_rows = y_rows if x_table == y_table else self.rows_for_source(x_table)
            raw_x_values = [row.get(x_column) for row in x_rows]
        elif x_override is not None:
            x_table, x_column = refs.parse_column_ref(x_override)
            x_rows = y_rows if x_table == y_table else self.rows_for_source(x_table)
            raw_x_values = [row.get(x_column) for row in x_rows]
        else:
            source = self.sources[y_table]
            raw_x_values = refs.resolve_index_x(source["index"], y_rows, len(y_rows))

        if x_categories is not None:
            x_values = [_category_or_none(value) for value in raw_x_values]
        else:
            x_values = [_to_plot_coordinate(value) for value in raw_x_values]

        size_values: list[float | None] | None = None
        size_label: str | None = None
        size_ref = artist.get("sizeBy")
        if size_ref is not None:
            size_table, size_column = refs.parse_column_ref(size_ref)
            size_rows = y_rows if size_table == y_table else self.rows_for_source(size_table)
            size_values = [_to_float(row.get(size_column)) for row in size_rows]
            size_label = size_column

        color_values: list[Any | None] | None = None
        color_kind: str | None = None
        color_label: str | None = None
        color_ref = artist.get("colorBy")
        if color_ref is not None:
            color_table, color_column = refs.parse_column_ref(color_ref)
            color_rows = y_rows if color_table == y_table else self.rows_for_source(color_table)
            raw_color_values = [row.get(color_column) for row in color_rows]
            color_label = artist.get("colorLabel") if artist.get("colorLabel") is not None else color_column
            non_null = [value for value in raw_color_values if value is not None]
            if non_null and all(_to_float(value) is not None for value in non_null):
                color_kind = "continuous"
                color_values = [_to_float(value) for value in raw_color_values]
            else:
                color_kind = "categorical"
                color_values = [str(value) if value is not None else None for value in raw_color_values]

        count = min(len(x_values), len(y_values))
        if size_values is not None:
            count = min(count, len(size_values))
        if color_values is not None:
            count = min(count, len(color_values))
        points = []
        sizes = [] if size_values is not None else None
        colors = [] if color_values is not None else None
        for index in range(count):
            x = x_values[index]
            y = y_values[index]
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

    def _figure_entries(self, table_spec_ids: set[str]) -> list[StoryFigureEntry]:
        """The table of figures: each figure and table once, where a reader first meets it."""

        image_references = {
            reference.src: reference
            for reference in reversed(story_image_references(self.story_markdown))
            if reference.is_figure
        }
        entries: dict[tuple[str, str], StoryFigureEntry] = {}
        for item in numbered_story_items(
            self.story_markdown,
            is_table=lambda view_id: (self.figure_views.get(view_id) or {}).get("ref") in table_spec_ids,
        ):
            if (item.kind, item.key) in entries:
                continue
            if item.kind == "figureView":
                figure_spec = self.figure_specs[self.figure_views[item.key]["ref"]]
                caption = figure_list_caption(figure_spec)
                anchor = item.key
                label = figure_spec_label(figure_spec)
            else:
                reference = image_references[item.key]
                caption = reference.list_caption or reference.caption
                anchor = self.image_assets_by_path[item.key]["id"]
                label = "Figure"
            entries[(item.kind, item.key)] = StoryFigureEntry(
                label=label, number=item.number, caption=caption, anchor=anchor
            )
        return list(entries.values())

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
