from __future__ import annotations

import base64
import csv
import hashlib
import io
import logging
from dataclasses import dataclass
from threading import RLock
from time import perf_counter
from typing import TYPE_CHECKING, Any, Mapping, Sequence

import pfig
import seriessource as ss

from .geometry import PageGeometry, StorySpacing
from pfig.mpl.data import column_cells
from pfig.mpl.source import Source, _blanked, _format_cell
from pfig.mpl.source import to_float as _to_float
from .logging_config import configure_logging
from .manifest import CodeTokens, FrontMatter, ImageAsset, Manifest
from .errors import LimelightError
from .reader import LimelightPackage, open_limelight
from .story_markdown import (
    CAPTION_LABEL_CLASS,
    figure_caption_markup,
    numbered_story_items,
    parse_story_blocks,
    story_image_references,
)
from .semantic import check_story
from .settings import load_settings
from .story_syntax import CodeToken, parse_code_tokens
from .typography import (
    figure_text,
    ResolvedFont,
    ResolvedSyntaxStyle,
    SyntaxStyle,
    TextStyle,
    Typography,
    font_face_css,
    resolve_fonts,
    resolve_syntax_style,
    syntax_overrides_from_settings,
)

if TYPE_CHECKING:
    from pfig.mpl import FigureText

logger = logging.getLogger(__name__)
timing_logger = logging.getLogger("limelight.timing")


# The desktop app and the pdf command need Qt, which is the `gui` extra so
# that a library-only install (a server building packages, say) stays small.
GUI_MISSING_MESSAGE = (
    "The Limelight desktop app and PDF export need PySide6, which is the `gui` extra: "
    'install with `pip install "limelight-app[gui]"` (or `pip install -e ".[gui]"` from a checkout).'
)


def _syntax_overrides() -> tuple[SyntaxStyle, ...]:
    """The settings file's syntax styles; a file that cannot be read raises, as it does for `LL`."""

    from .settings import settings_path

    settings = load_settings()
    try:
        return syntax_overrides_from_settings(settings)
    except (LimelightError, ValueError) as error:
        raise LimelightError(f"{settings_path()}: {error}") from None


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
        manifest, _ = package.checked()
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


_EXPORT_BLOCK_ROWS = 1_000_000
_CSV_SIZE_ESTIMATE_SAMPLE_ROWS = 200


# The story's type is the document's `typography` block (see typography.py):
# sizes are in points, the page prints at those points, and on screen a
# point is 4/3 of a CSS pixel. CSS_PIXELS_PER_INCH is what makes it so: it is
# the resolution a figure is laid out at, so that a label drawn at the body's
# points comes out as the story's pixels and a plot reads as part of the page
# rather than as something pasted into it.
CSS_PIXELS_PER_INCH = 96.0


@dataclass(frozen=True)
class StoryFigureViewState:
    """A figure view as the story places it: what it draws, and its number."""

    figure_view_id: str
    figure_id: str
    number: int | None = None
    actions: tuple[pfig.Action, ...] = ()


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


def figure_label(figure: pfig.Figure) -> str:
    """The word a figure is numbered under: tables have their own count."""

    return "Table" if figure.table is not None else "Figure"


def figure_list_caption(figure: pfig.Figure) -> str:
    """What the table of figures calls a figure."""

    return figure.caption or figure.title


def figure_view_caption_markup(figure: pfig.Figure, number: int | None, *, label_style: str = "") -> str:
    """The caption under a figure view: its number, then its caption.

    A view with no caption is captioned with its title instead, so the number
    a cross-reference points at is always printed somewhere a reader can see.
    """

    return figure_caption_markup(
        number,
        figure.caption or figure.title,
        label_style=label_style,
        label=figure_label(figure),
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

# The blocks of prose that `block_gap_mm` separates. Headings and figures have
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

    On screen the story is a column of widgets ``block_gap_mm`` apart, with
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






class LimelightRuntime(Source):
    """A package's story and figures, as the app, the PDF and the CLI show them: a
    pfig.mpl `Source` of its figures and datasets, with its manifest, story,
    typography and fonts."""

    def __init__(
        self,
        package: LimelightPackage,
        manifest: Manifest,
        *,
        debug_timing: bool = False,
    ) -> None:
        self._set_up(package, manifest, figures=package.figures(), datasets=package.datasets(),
                     story_markdown=package.read_text(manifest.story.document_path), debug_timing=debug_timing)

    @classmethod
    def from_parts(
        cls,
        figures: dict[str, pfig.FigurePackage],
        datasets: dict[str, ss.RecordingSpec],
        *,
        page: PageGeometry,
        typography: Typography,
        files: Mapping[str, bytes] | None = None,
    ) -> "LimelightRuntime":
        """A runtime of figures alone, with no package: their documents and
        recordings (by id), laid out on `page` in `typography`, and the
        files their maps draw (by their path in a package). What draws a
        figure package's preview."""
        from .manifest import BuiltinSource, Font, Story
        from .typography import builtin_fonts

        fonts = tuple(Font(id=font_id, family=builtin_fonts()[font_id].family, source=BuiltinSource())
                      for font_id in typography.font_ids() if font_id in builtin_fonts())
        manifest = Manifest(title="figures", authors=(), fonts=fonts,
                            story=Story(document_path="story/index.md", page=page, spacing=StorySpacing(),
                                        typography=typography))
        runtime = cls.__new__(cls)
        runtime._set_up(None, manifest, figures=dict(figures), datasets=dict(datasets), story_markdown="",
                        files=dict(files or {}))
        return runtime

    def _set_up(
        self,
        package: LimelightPackage | None,
        manifest: Manifest,
        *,
        figures: dict[str, pfig.FigurePackage],
        datasets: dict[str, ss.RecordingSpec],
        story_markdown: str,
        files: dict[str, bytes] | None = None,
        debug_timing: bool = False,
    ) -> None:
        self.package = package
        # A runtime of figures alone holds the files their maps draw.
        self._set_up_source(figures, datasets, files=files, timing=TimingProbe(debug_timing))
        self.manifest = manifest
        # Debug mode (`debug_ui`, a Source's): the app shows what it is doing
        # on top of the document - the large-series badge (raw samples or ~N
        # samples/bucket) on each axes, and each static figure's render time
        # under it. Toggled from View > Debug Mode and from a figure window's
        # toolbar; one flag, so every window agrees.
        # The figures in the order the project lists them.
        self.figure_order = list(self.figures)

        story = manifest.story
        self.story_path = story.document_path
        # What the document asks for, and what it is being shown at. The two
        # differ when a reader changes the page from the View menu; the
        # declared one is kept so it can be restored.
        self.declared_page_geometry: PageGeometry = story.page
        self.page_geometry = self.declared_page_geometry
        self.story_spacing: StorySpacing = story.spacing
        self.typography: Typography = story.typography
        front_matter = manifest.front_matter or FrontMatter()
        self.show_cover_page = front_matter.cover_page
        self.show_table_of_contents = front_matter.table_of_contents
        self.show_table_of_figures = front_matter.table_of_figures
        self.cover_label = front_matter.cover_label
        self.cover_date = front_matter.cover_date
        # The reader's own syntax styles, which win over the document's name by name.
        self.syntax_overrides: tuple[SyntaxStyle, ...] = _syntax_overrides()
        self.fonts: dict[str, ResolvedFont] = resolve_fonts(manifest.fonts, package)
        self.story_markdown = story_markdown
        self.story_blocks, self.story_sections = parse_story_blocks(self.story_markdown)
        self.story_figure_view_ids = [
            block["figureView"]
            for block in self.story_blocks
            if _is_story_figure_block(block)
        ]
        check_story(self.story_markdown, manifest, self.figures)

        # Every "Figure N." and "Table N." is worked out here, from the story,
        # in the order a reader meets each view and image; the manifest stores
        # none of them. Tables are counted on their own.
        self._figure_view_numbers: dict[str, int] = {}
        self._image_numbers: dict[str, int] = {}
        for item in numbered_story_items(
            self.story_markdown,
            is_table=self._is_table_view,
        ):
            numbers = self._figure_view_numbers if item.kind == "figureView" else self._image_numbers
            numbers.setdefault(item.key, item.number)

        self.image_assets: dict[str, ImageAsset] = {asset.id: asset for asset in manifest.assets}
        # Labelled code blocks' tokens, read when a block first asks for them.
        self.code_tokens_assets: dict[str, CodeTokens] = {entry.id: entry for entry in manifest.code_tokens}
        self._code_tokens: dict[str, list[CodeToken] | None] = {}
        self.image_assets_by_path: dict[str, ImageAsset] = {
            asset.path: asset for asset in self.image_assets.values()
        }
        self.story_figure_entries = self._figure_entries()
        # Story images are read from the package and base64 encoded on demand,
        # from the markdown render worker, so the cache needs a lock like the
        # others here.
        self._image_data_urls: dict[str, str] = {}
        self._image_data_urls_lock = RLock()

    def urls(self) -> list[tuple[str, ss.Url]]:
        """Every `url` file a dataset reads, with the dataset's id, once each."""
        return [(dataset_id, url) for dataset_id, spec in self.datasets.items() for url in spec.urls()]

    def close(self) -> None:
        if self.package is not None:
            self.package.close()

    def read_text(self, path: str) -> str:
        """A file of the package (or, for figures alone, of their files) as text."""
        if self.package is None:
            return super().read_text(path)
        return self.package.read_text(path)

    def control_parameter_value(self, control_parameter_id: str) -> str | float | None:
        return self.control_parameter_values.get(control_parameter_id)

    def set_control_parameter_value(self, control_parameter_id: str, value: str | float) -> bool:
        control_parameter = self.control_parameters.get(control_parameter_id)
        if control_parameter is None:
            raise KeyError(f"Unknown control parameter {control_parameter_id!r}")

        normalized_value: str | int | float
        if isinstance(control_parameter, pfig.DiscreteParameter):
            normalized_value = str(value)
            allowed = {option.value for option in control_parameter.options}
            if normalized_value not in allowed:
                raise ValueError(f"{normalized_value!r} is not a valid value for control parameter {control_parameter_id!r}")
        else:
            if isinstance(control_parameter, pfig.IntegerParameter):
                if isinstance(value, bool):
                    raise ValueError(f"{value!r} is not a valid integer for control parameter {control_parameter_id!r}")
                normalized_value = int(value)
            else:
                float_value = _to_float(value)
                if float_value is None:
                    raise ValueError(f"{value!r} is not a valid float for control parameter {control_parameter_id!r}")
                normalized_value = float_value
            minimum, maximum = control_parameter.min, control_parameter.max
            if not minimum <= normalized_value <= maximum:
                raise ValueError(
                    f"{normalized_value!r} is outside {minimum!r}..{maximum!r} for control parameter {control_parameter_id!r}"
                )

        if self.control_parameter_values.get(control_parameter_id) == normalized_value:
            return False
        self.control_parameter_values[control_parameter_id] = normalized_value
        return True

    @property
    def project_title(self) -> str:
        return self.manifest.title

    @property
    def document_version(self) -> str | None:
        return self.manifest.document_version

    @property
    def manifest_sha8(self) -> str:
        return hashlib.sha256(self.package.manifest_bytes()).hexdigest()[:8]

    def rows_for_dataset(self, dataset_id: str) -> list[dict[str, Any]]:
        """The rows of a dataset's first table, each a dict of its columns'
        values (`column_cells`): an adapter over `table`."""
        spec = self.dataset(dataset_id)
        table = spec.tables[0]
        names = table.columns.names()
        data = self.table(dataset_id, names)
        cells = [column_cells(data.values[name], table.columns[name]) for name in names]
        return [dict(zip(names, row)) for row in zip(*cells)]

    def estimate_table_csv_size_bytes(self, dataset_id: str, column: str | None) -> int:
        preview = self.table_preview(dataset_id, column, limit=_CSV_SIZE_ESTIMATE_SAMPLE_ROWS)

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

    def export_table_csv(self, dataset_id: str, column: str | None, dest_path: str) -> None:
        """Writes a dataset's first table (or one column) as a CSV, a block of
        rows at a time."""
        spec = self.dataset(dataset_id)
        names = [column] if column is not None else spec.tables[0].columns.names()
        table = spec.table_of(*names)
        with open(dest_path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(names)
            with spec.open() as recording:
                readers = [recording.column(name) for name in names]
                low, high = readers[0].positions
                for start in range(low, high, _EXPORT_BLOCK_ROWS):
                    end = min(start + _EXPORT_BLOCK_ROWS, high)
                    cells = [column_cells(_blanked(spec, reader, start, end), table.columns[reader.name])
                             for reader in readers]
                    for row in zip(*cells):
                        writer.writerow([_format_cell(value) for value in row])

    def _is_table_view(self, view_id: str) -> bool:
        """Whether a view is of a table figure (tables are numbered on their own)."""
        found = self.views.get(view_id)
        return found is not None and self.figures[found[0]].figure.table is not None

    def image_number(self, src: str) -> int | None:
        """The figure number of a story image, if it has one.

        An image written inline within a sentence is not a figure and is not
        numbered.
        """

        if src not in self.image_assets_by_path:
            return None
        return self._image_numbers.get(src)

    def _figure_entries(self) -> list[StoryFigureEntry]:
        """The table of figures: each figure and table once, where a reader first meets it."""

        image_references = {
            reference.src: reference
            for reference in reversed(story_image_references(self.story_markdown))
            if reference.is_figure
        }
        entries: dict[tuple[str, str], StoryFigureEntry] = {}
        for item in numbered_story_items(
            self.story_markdown,
            is_table=self._is_table_view,
        ):
            if (item.kind, item.key) in entries:
                continue
            if item.kind == "figureView":
                figure_model = self.figures[self.views[item.key][0]].figure
                caption = figure_list_caption(figure_model)
                anchor = item.key
                label = figure_label(figure_model)
            else:
                reference = image_references[item.key]
                caption = reference.caption
                anchor = self.image_assets_by_path[item.key].id
                label = "Figure"
            entries[(item.kind, item.key)] = StoryFigureEntry(
                label=label, number=item.number, caption=caption, anchor=anchor
            )
        return list(entries.values())

    def image_anchor(self, src: str) -> str | None:
        """The id a cross-reference link navigates to for a story image."""

        asset = self.image_assets_by_path.get(src)
        return asset.id if asset is not None else None

    def image_display_width(self, src: str) -> str | None:
        """The CSS width an asset asks to be drawn at, if it asks for one.

        A width written at the reference in the story overrides this; the
        renderer decides that, since only it sees both.
        """

        asset = self.image_assets_by_path.get(src)
        if asset is None:
            return None

        width = asset.display_width
        if width is None:
            return None
        suffix = "mm" if isinstance(width, pfig.Millimetres) else "%"
        return f"{width.value:g}{suffix}"

    def image_bytes(self, src: str) -> bytes | None:
        """A packaged image's file, or None if it is not declared.

        Only a declared asset can be read, so this, rather than a path, decides
        what a story can reach.
        """

        asset = self.image_assets_by_path.get(src)
        if asset is None:
            return None
        return self.package.read_bytes(asset.path)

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

        media_type = "image/png" if asset.format == "png" else "image/jpeg"
        encoded = base64.b64encode(self.package.read_bytes(asset.path)).decode("ascii")
        data_url = f"data:{media_type};base64,{encoded}"
        with self._image_data_urls_lock:
            self._image_data_urls[src] = data_url
        return data_url

    def figure_view_number(self, figure_view_id: str) -> int | None:
        """The number printed for one figure view: its place among the figures,
        or the tables, as the story shows them. None for a view the story never shows.
        """

        return self._figure_view_numbers.get(figure_view_id)

    def figure_view_heading(self, figure_id: str, *, number: int | None = None) -> str:
        """How one figure is titled, with its story number when it has one.

        A figure on its own has no number. Numbers belong to the story
        sequence, and a figure can be shown by several views at several
        different numbers, so falling back to the figure's position in the
        manifest would print a second, unrelated "Figure N" for the same plot -
        which is exactly what the Figures tab used to show.
        """

        figure_model = self.figures[figure_id].figure
        title = figure_model.title
        if number is None:
            return title
        return f"{figure_label(figure_model)} {number}. {title}"

    def code_tokens(self, code_id: str) -> list[CodeToken] | None:
        """A code block's labelled tokens; None, set plain, when they are not declared or not readable."""

        if code_id not in self._code_tokens:
            entry = self.code_tokens_assets.get(code_id)
            tokens = None
            if entry is None:
                logger.warning("The story names code tokens %r, which the package does not declare", code_id)
            else:
                try:
                    tokens = parse_code_tokens(self.package.read_bytes(entry.path), f"CodeTokens {code_id!r}")
                except (OSError, ValueError) as error:
                    logger.warning("Setting code block %r plain: %s", code_id, error)
            self._code_tokens[code_id] = tokens
        return self._code_tokens[code_id]

    def syntax_style(self, label: str) -> ResolvedSyntaxStyle:
        """How a token labelled ``label`` is set: the reader's overrides, then the document's styles."""

        return resolve_syntax_style(label, self.syntax_overrides, self.typography.syntax)

    def figure_text(self) -> "FigureText":
        """The document's typography as the figure renderer takes it, made once."""

        if self._figure_text is None:
            self._figure_text = figure_text(self.typography, self.fonts)
        return self._figure_text

    def figure_view_caption_markup(self, figure_id: str, *, number: int | None = None) -> str:
        """What is written under one figure view, as ``figure_view_caption_markup`` makes it.

        The label's style travels inline: this markup goes to a widget with
        no stylesheet to reach the label's class.
        """

        return figure_view_caption_markup(
            self.figures[figure_id].figure,
            number,
            label_style=self.typography.caption_label.inline_css(self.fonts),
        )

    def figure_views_of(self, figure_id: str) -> list[str]:
        """The id of every view of one figure, in the order a reader meets them.

        Views the story never shows have no number and come last.
        """

        views = [view_id for view_id, (of, _) in self.views.items() if of == figure_id]
        return sorted(
            views,
            key=lambda view_id: (
                self.figure_view_number(view_id) is None,
                self.figure_view_number(view_id) or 0,
            ),
        )

    def figure_view_by_id(self, figure_view_id: str) -> tuple[str, pfig.View]:
        """A view, with the id of the figure it is of."""
        found = self.views.get(figure_view_id)
        if found is None:
            raise LimelightError(f"Unknown FigureView {figure_view_id!r}")
        return found

    def figure_view_state(self, block: Any) -> StoryFigureViewState | None:
        """The figure view a story block places; None for a block of text."""

        if not isinstance(block, dict) or "figureView" not in block:
            return None
        figure_id, view = self.figure_view_by_id(block["figureView"])
        return StoryFigureViewState(
            figure_view_id=view.id,
            figure_id=figure_id,
            number=self.figure_view_number(view.id),
            actions=view.actions,
        )


def _is_story_figure_block(block: Any) -> bool:
    return isinstance(block, dict) and "figureView" in block


def figure_controls(figure: pfig.Figure) -> tuple[pfig.Form, ...]:
    """A figure's forms of controls, in order."""
    return figure.forms
