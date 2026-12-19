"""Render a Limelight story to a paginated PDF document.

The story's Markdown is written out as Typst (see story_typst), each figure
view is drawn by matplotlib straight to a PDF of its own, and Typst lays the
whole thing out and writes the document. A figure drawn to PDF stays vector,
and carries its fonts inside it, so its labels print in the document's faces
at the document's sizes.

Figures are drawn by `figure_render`, which imports no Qt, so a document is
built without a running application.
"""

from __future__ import annotations

import io
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable, Mapping, Sequence

from .geometry import DEFAULT_PAGE_HEIGHT_MM, DEFAULT_PAGE_WIDTH_MM
from .app import (
    CSS_PIXELS_PER_INCH,
    MM_PER_INCH,
    LimelightRuntime,
    figure_aspect,
    figure_spec_label,
    figure_width_px,
    table_view_cell_styles,
    table_view_column_alignment,
    table_view_column_formats,
    table_view_column_width,
    table_view_header_styles,
    table_view_row_limit,
)
from .story_typst import (
    NOTE_COLOUR,
    RULE_COLOUR,
    StoryTypstRenderer,
    TypstImage,
    TypstPage,
    TypstSpacing,
    typst_caption,
    typst_preamble,
    typst_string,
    typst_text,
)
from .images import ImageConversionError, check_svg_is_safe
from .semantic import optional_field
from .typography import MATHS_FONTS

logger = logging.getLogger(__name__)

# A viewport width has no physical size, so a PDF of one falls back to the
# default page: A4.
FALLBACK_PAGE_WIDTH_MM = DEFAULT_PAGE_WIDTH_MM

# A figure can't break across pages, so on a paged story it is kept to the page's height less
# this much: room for the heading above it, its caption below, and the gaps between.
FIGURE_PAGE_RESERVE_MM = 35.0
FALLBACK_PAGE_HEIGHT_MM = DEFAULT_PAGE_HEIGHT_MM

# The cover's colours, the story panel's too.
COVER_BACKGROUND = "#f7f9fc"
COVER_ACCENT_COLOUR = "#2367a5"
COVER_TITLE_COLOUR = "#172b4d"
COVER_TEXT_COLOUR = "#526174"
COVER_DATE_COLOUR = "#6b7280"

# Marks the metadata a table of figures is made from.
FIGURE_INDEX_KIND = "limelight-figure"

# Where the document keeps what it draws on, beside its source.
FIGURES_DIR = "figures"
IMAGES_DIR = "images"
STORY_SOURCE = "story.typ"


# A figure's artists are vector unless one is this many points or more: past
# that a vector path costs more to store and to draw than it shows, and a
# reader's viewer crawls. Below it, which is every ordinary plot, the figure
# stays sharp at any zoom.
DEFAULT_RASTERIZE_ABOVE_POINTS = 5000
# The resolution a rasterised artist is drawn at. The axes, labels and text
# around it stay vector.
DEFAULT_RASTER_DPI = 300


class PdfExportError(Exception):
    """Raised when a story could not be written to PDF."""


@dataclass(frozen=True)
class FigurePdfOptions:
    """How a story's figures are drawn into its PDF.

    An artist - a line, a scatter, a filled band - with more than
    ``rasterize_above_points`` points is drawn as an image at ``raster_dpi``;
    None keeps every artist vector, however large.
    """

    rasterize_above_points: int | None = DEFAULT_RASTERIZE_ABOVE_POINTS
    raster_dpi: int = DEFAULT_RASTER_DPI

    def __post_init__(self) -> None:
        if self.rasterize_above_points is not None and self.rasterize_above_points < 0:
            raise ValueError(f"rasterizeAbovePoints {self.rasterize_above_points!r} must not be negative")
        if self.raster_dpi <= 0:
            raise ValueError(f"rasterDpi {self.raster_dpi!r} must be positive")

    @classmethod
    def from_settings(cls, pdf_settings: Mapping[str, Any]) -> "FigurePdfOptions":
        """The options a settings file's `pdf` block asks for, defaults for what it leaves out.

        ``"rasterizeAbovePoints": null`` keeps every figure vector.
        """

        threshold = pdf_settings.get("rasterizeAbovePoints", DEFAULT_RASTERIZE_ABOVE_POINTS)
        return cls(
            rasterize_above_points=None if threshold is None else int(threshold),
            raster_dpi=int(pdf_settings.get("rasterDpi", DEFAULT_RASTER_DPI)),
        )


def artist_point_count(artist: Any) -> int:
    """How many points an artist draws: what makes it costly as vector."""

    from matplotlib.collections import Collection
    from matplotlib.lines import Line2D

    if isinstance(artist, Line2D):
        return len(artist.get_xydata())
    if isinstance(artist, Collection):
        # A scatter is one marker path at many offsets; a filled band or a
        # line collection is many vertices in few paths.
        offsets = artist.get_offsets()
        if len(offsets) > 1:
            return len(offsets)
        return sum(len(path.vertices) for path in artist.get_paths())
    return 0


def rasterize_large_artists(figure: Any, above_points: int | None) -> int:
    """Mark every artist in ``figure`` with more than ``above_points`` points to be rasterised.

    Returns how many were. Only the artist itself becomes an image; the
    axes, ticks, labels and legend stay vector.
    """

    if above_points is None:
        return 0
    rasterized = 0
    for axes in figure.axes:
        for artist in axes.get_children():
            if artist_point_count(artist) > above_points:
                artist.set_rasterized(True)
                rasterized += 1
    return rasterized


def render_figure_pdf(
    runtime: LimelightRuntime,
    figure_id: str,
    output_path: Path,
    *,
    figure_view_index: int | None = None,
    figure_view_actions: Sequence[dict[str, Any]] = (),
    parameter_values: dict[str, Any] | None = None,
    width: int,
    height: int,
    layout_dpi: float = CSS_PIXELS_PER_INCH,
    rasterize_above_points: int | None = None,
    raster_dpi: int = 300,
) -> Path:
    """Draw one figure view, ``width`` by ``height`` pixels at ``layout_dpi``, to a PDF.

    The PDF is the figure at its printed size, vector, with its fonts
    embedded in it, so the story's PDF can place it as it is. An artist with
    more than ``rasterize_above_points`` points is drawn as an image at
    ``raster_dpi`` instead; everything around it stays vector.
    """

    start_time = runtime.timing.start()
    import matplotlib

    from .figure_render import static_figure_view

    figure = static_figure_view(
        runtime,
        figure_id,
        figure_view_index=figure_view_index,
        figure_view_actions=figure_view_actions,
        parameter_values=parameter_values,
        width=width,
        height=height,
        layout_dpi=layout_dpi,
    )
    rasterized = rasterize_large_artists(figure, rasterize_above_points)
    # TrueType rather than matplotlib's default Type 3, so the text in a
    # figure is text a reader can select and search. The dpi reaches only
    # what was rasterised.
    with matplotlib.rc_context({"pdf.fonttype": 42}):
        figure.savefig(output_path, format="pdf", dpi=raster_dpi)
    runtime.timing.log(
        "story.static_figure_view.render_pdf",
        start_time,
        [
            ("figure", figure_id),
            ("width", width),
            ("height", height),
            ("rasterized", rasterized),
        ],
    )
    return output_path


def is_story_text_block(block: Any) -> bool:
    return isinstance(block, str) or (isinstance(block, dict) and bool(block.get("markdown")))


def _story_block_markdown(block: Any) -> str:
    if isinstance(block, str):
        return block
    return str(block["markdown"])


@dataclass(frozen=True)
class PrintedPage:
    """The physical page a story prints on, resolved from its geometry.

    A ``height_mm`` of None is one sheet as long as the story, which is what
    a continuous story already is on screen.
    """

    width_mm: float
    height_mm: float | None
    margin_lr_mm: float
    margin_tb_mm: float

    @property
    def content_width_mm(self) -> float:
        return max(1.0, self.width_mm - 2 * self.margin_lr_mm)

    @property
    def content_width_px(self) -> int:
        """The column in CSS pixels: what a figure is laid out to."""

        return max(1, int(round(self.content_width_mm / MM_PER_INCH * CSS_PIXELS_PER_INCH)))

    @property
    def figure_max_height_px(self) -> int | None:
        """The tallest a figure may be drawn, in CSS pixels, so it fits on a page with its
        heading and caption; None on a continuous page, which grows to fit."""

        if self.height_mm is None:
            return None
        height_mm = self.height_mm - 2 * self.margin_tb_mm - FIGURE_PAGE_RESERVE_MM
        return max(1, int(height_mm / MM_PER_INCH * CSS_PIXELS_PER_INCH))


def printed_page(runtime: LimelightRuntime) -> PrintedPage:
    """Resolve a story's page geometry to something a printer can use.

    A viewport width has no physical size, so it prints on A4.
    """

    geometry = runtime.page_geometry
    return PrintedPage(
        width_mm=geometry.width_mm if geometry.width_mm is not None else FALLBACK_PAGE_WIDTH_MM,
        height_mm=geometry.height_mm,
        margin_lr_mm=geometry.margin_lr_mm,
        margin_tb_mm=geometry.margin_tb_mm,
    )


def build_story_typst(
    runtime: LimelightRuntime,
    root: Path,
    *,
    figure_options: FigurePdfOptions | None = None,
    on_figure_progress: Callable[[int, int], bool] | None = None,
    figure_problems: list[str] | None = None,
) -> str:
    """Build the Typst source for ``runtime``'s story, drawing what it needs under ``root``.

    A figure that cannot be drawn does not stop the document: a notice
    stands in its place, and what went wrong is appended to
    ``figure_problems`` if one is given.

    Figures are drawn to ``root/figures`` and story images copied to
    ``root/images``; the source names both relative to ``root``, which is
    the root it is compiled against.

    ``on_figure_progress`` is called before each figure is rendered with the
    1-based figure number and the total figure count; returning ``False``
    cancels the export.
    """

    blocks = list(runtime.story_blocks)
    figure_total = sum(1 for block in blocks if not is_story_text_block(block))
    page = printed_page(runtime)

    states = [
        runtime.figure_view_state(block)
        for block in blocks
        if not is_story_text_block(block)
    ]
    anchors = {state.figure_view_id for state in states if state is not None}
    anchors.update(_image_anchors(runtime))
    text_renderer = StoryTypstRenderer(
        _StoryImageFiles(runtime, root),
        runtime.image_number,
        runtime.image_anchor,
        runtime.image_display_width,
        anchors,
        paged=page.height_mm is not None,
        syntax_style=runtime.syntax_style,
        code_tokens=runtime.code_tokens,
        figure_marker=_figure_page_marker if runtime.show_table_of_figures else None,
    )

    parts: list[str] = []
    if _needs_document_title(blocks) and not runtime.show_cover_page:
        parts.append(f"= {typst_text(runtime.project_title)}")

    figure_number = 0
    state_iter = iter(states)
    for block in blocks:
        if is_story_text_block(block):
            parts.append(text_renderer.render(_story_block_markdown(block)))
            continue

        state = next(state_iter)
        if state is None:
            continue

        figure_number += 1
        if on_figure_progress is not None and not on_figure_progress(figure_number, figure_total):
            raise PdfExportError("Export cancelled")
        # A figure shown again has no label, and is not listed again either.
        label = text_renderer.label(state.figure_view_id)
        marker = _figure_page_marker(state.figure_view_id) if label and runtime.show_table_of_figures else ""
        figure = _figure_typst(runtime, figure_options or FigurePdfOptions(), state, page, root, figure_problems, marker=marker)
        parts.append(figure + label)

    preamble = typst_preamble(
        title=runtime.project_title,
        page=TypstPage(page.width_mm, page.height_mm, page.margin_lr_mm, page.margin_tb_mm),
        spacing=TypstSpacing(
            block_gap_mm=runtime.story_spacing.block_gap_mm,
            figure_gap_mm=runtime.story_spacing.figure_gap_mm,
            heading_gap_before_mm=runtime.story_spacing.heading_gap_before_mm,
            heading_gap_after_mm=runtime.story_spacing.heading_gap_after_mm,
            figure_gap_after_mm=runtime.story_spacing.effective_figure_gap_after_mm,
        ),
        typography=runtime.typography,
        fonts=runtime.fonts,
    )
    body = "\n\n".join(part for part in parts if part)
    return preamble + "\n\n" + _front_matter_typst(runtime, page) + body + "\n"


def _front_matter_typst(runtime: LimelightRuntime, page: PrintedPage) -> str:
    """The cover, contents and table of figures, and the story's numbered footer.

    Each is a ``#page`` of its own, so nothing it sets - the cover's colour,
    its lack of margins - carries on into the story. They are the story's page
    size and are not numbered: page 1 is the story's first.
    """

    if not (runtime.show_cover_page or runtime.show_table_of_contents or runtime.show_table_of_figures):
        return ""

    # A continuous story has no page height to take, so its front matter gets
    # an ordinary page's.
    height_mm = FALLBACK_PAGE_HEIGHT_MM if page.height_mm is None else page.height_mm
    size = f"width: {page.width_mm:g}mm, height: {height_mm:g}mm"
    parts: list[str] = []
    if runtime.show_cover_page:
        parts.append(_cover_page_typst(runtime, size))
    # An empty list is left out, as the viewer leaves it out.
    if runtime.show_table_of_contents and any(section.level <= 3 for section in runtime.story_sections):
        parts.append(
            f"#page({size}, numbering: none)[\n"
            f"{_front_matter_heading('Contents')}\n"
            "#outline(title: none, depth: 3)\n"
            "]"
        )
    if runtime.show_table_of_figures and runtime.story_figure_entries:
        parts.append(_table_of_figures_typst(runtime, size))
    footer_text = f'#text(size: 8pt, fill: rgb("{NOTE_COLOUR}"))'
    parts.append(
        '#set page(numbering: "1", footer: context [\n'
        f'  #line(length: 100%, stroke: 0.5pt + rgb("{RULE_COLOUR}"))\n'
        "  #v(1.5mm, weak: true)\n"
        f"  #grid(columns: (1fr, auto), gutter: 4mm, [{footer_text}[{typst_text(runtime.project_title)}]], "
        f"[{footer_text}[#counter(page).display()]])\n"
        "])\n"
        "#counter(page).update(1)"
    )
    return "\n".join(parts) + "\n\n"


def _front_matter_heading(text: str) -> str:
    # Text, not a heading, so that the contents do not list themselves.
    return f'#text(size: 24pt, weight: 700, fill: rgb("{COVER_TITLE_COLOUR}"))[{typst_text(text)}]\n#v(8mm)'


def _cover_page_typst(runtime: LimelightRuntime, size: str) -> str:
    """The cover. Its block is placed by shares of the page, so it fits one of any size."""

    project = runtime.manifest["project"]
    lines = []
    if runtime.cover_label is not None:
        lines.append(
            f'#text(size: 10pt, weight: 700, tracking: 1.2pt, fill: rgb("{COVER_ACCENT_COLOUR}"))'
            f"[{typst_text(runtime.cover_label.upper())}]\n#v(10mm)"
        )
    lines.append(
        f'#text(size: 31pt, weight: 700, fill: rgb("{COVER_TITLE_COLOUR}"))[{typst_text(runtime.project_title)}]'
    )
    subtitle = optional_field(project, "subtitle")
    if subtitle is not None:
        lines.append(f'#v(8mm)\n#text(size: 18pt, fill: rgb("{COVER_TEXT_COLOUR}"))[{typst_text(subtitle)}]')
    if project["authors"]:
        authors = typst_text(", ".join(project["authors"]))
        lines.append(f'#v(14mm)\n#text(size: 12pt, fill: rgb("{COVER_TEXT_COLOUR}"))[{authors}]')
    if runtime.cover_date is not None:
        lines.append(
            f'#v(4mm)\n#text(size: 10pt, fill: rgb("{COVER_DATE_COLOUR}"))[{typst_text(runtime.cover_date)}]'
        )
    body = "\n".join(lines)
    return (
        f'#page({size}, margin: 0mm, fill: rgb("{COVER_BACKGROUND}"), numbering: none)[\n'
        f'#place(top + left, rect(width: 100%, height: 8mm, fill: rgb("{COVER_ACCENT_COLOUR}")))\n'
        f"#place(top + left, dx: 11%, dy: 16.5%, block(width: 78%)[\n{body}\n])\n"
        "]"
    )


def _table_of_figures_typst(runtime: LimelightRuntime, size: str) -> str:
    """The viewer's table of figures, with the page each figure starts on.

    Typst is asked only for the pages, from each figure's marker. A figure
    listed without one is an error in Typst rather than a missing number.
    """

    lines = []
    for entry in runtime.story_figure_entries:
        anchor = typst_string(entry.anchor)
        lines.append(
            "  grid(columns: (1fr, auto), gutter: 4mm,\n"
            f"    link(label({anchor}), [{typst_text(entry.text)}]),\n"
            f"    align(right, str(pages.at({anchor}))),\n"
            "  )"
        )
    return (
        f"#page({size}, numbering: none)[\n"
        f"{_front_matter_heading('Table of Figures')}\n"
        "#context {\n"
        "  let pages = (:)\n"
        "  for found in query(metadata) {\n"
        "    let value = found.value\n"
        f"    if type(value) == dictionary and value.at(\"kind\", default: none) == {typst_string(FIGURE_INDEX_KIND)} {{\n"
        "      pages.insert(value.anchor, counter(page).at(found.location()).first())\n"
        "    }\n"
        "  }\n"
        + "\n".join(lines)
        + "\n}\n]"
    )


def _figure_page_marker(anchor: str) -> str:
    """What the table of figures finds a figure's page by: the first thing in the figure's block."""

    return f"#metadata((kind: {typst_string(FIGURE_INDEX_KIND)}, anchor: {typst_string(anchor)}))"


def _needs_document_title(blocks: Sequence[Any]) -> bool:
    """Only add a title heading when the story does not already open with one."""

    for block in blocks:
        if is_story_text_block(block):
            return not _story_block_markdown(block).lstrip().startswith("# ")
    return True


def _image_anchors(runtime: LimelightRuntime) -> set[str]:
    anchors = set()
    for src in runtime.image_assets_by_path:
        anchor = runtime.image_anchor(src)
        if anchor is not None:
            anchors.add(anchor)
    return anchors


class _StoryImageFiles:
    """Copies each story image out of the package, once, for the document to draw."""

    def __init__(self, runtime: LimelightRuntime, root: Path) -> None:
        self._runtime = runtime
        self._root = root
        self._placed: dict[str, TypstImage | None] = {}

    def __call__(self, src: str) -> TypstImage | None:
        if src not in self._placed:
            self._placed[src] = self._place(src)
        return self._placed[src]

    def _place(self, src: str) -> TypstImage | None:
        data = self._runtime.image_bytes(src)
        if data is None:
            return None

        asset = self._runtime.image_assets_by_path[src]
        # Validation allows an image one other file: the SVG it was drawn from.
        svg_paths = [fingerprint["path"] for fingerprint in asset["fileFingerprints"] if fingerprint["path"] != asset["path"]]

        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            width_px = image.width
        if svg_paths:
            data = self._runtime.package.read_bytes(svg_paths[0])
            # Checked again: the package may not have come from Limelight's writer.
            try:
                check_svg_is_safe(data)
            except ImageConversionError as error:
                raise PdfExportError(f"ImageAsset {asset['id']!r} SVG: {error}") from error
            extension = ".svg"
        else:
            extension = ".png" if asset["format"] == "png" else ".jpg"
        relative = f"{IMAGES_DIR}/image-{len(self._placed)}{extension}"
        target = self._root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        # The story panel draws an image at its pixels in CSS pixels, and so
        # does the page.
        return TypstImage(relative, width_px / CSS_PIXELS_PER_INCH * MM_PER_INCH)


def _figure_typst(
    runtime: LimelightRuntime,
    figure_options: FigurePdfOptions,
    state: Any,
    page: PrintedPage,
    root: Path,
    problems: list[str] | None = None,
    *,
    marker: str = "",
) -> str:
    """A figure's block. ``marker`` goes first inside it, or before a notice in its place."""

    figure_spec = runtime.figure_specs.get(state.figure_id)
    if figure_spec is None:
        if problems is not None:
            problems.append(f"Unknown figure {state.figure_id!r}")
        return marker + _notice_typst(f"Unknown figure {state.figure_id!r}")

    caption = typst_caption(
        state.index, figure_spec.get("caption") or figure_spec["title"], label=figure_spec_label(figure_spec)
    )
    caption_argument = f", caption: [{caption}]" if caption else ""
    heading = runtime.figure_view_heading(state.figure_id, index=state.index)
    try:
        if figure_spec["tableViewSpecs"]:
            # Tables carry no drawn-in title, so they get one of their own.
            body = (
                f"[{marker}#ll-table-heading[{typst_text(figure_spec['title'])}]\n"
                f"{_table_view_typst(runtime, figure_spec)}]"
            )
            # A table may be longer than a page, so it runs on across pages
            # (repeating its header row) instead of being kept in one piece.
            return f"#ll-table-figure({body}{caption_argument})"
        body, width = _figure_image_typst(runtime, figure_options, state, figure_spec, page, root)
    except Exception as error:
        logger.exception("Could not render figure %s for PDF export", state.figure_id)
        if problems is not None:
            problems.append(f"Could not render {heading}: {error}")
        return marker + _notice_typst(f"Could not render {heading}: {error}")

    if marker:
        body = f"[{marker}#{body}]"
    return f"#ll-figure({body}, width: {width}{caption_argument})"


def _figure_image_typst(
    runtime: LimelightRuntime,
    figure_options: FigurePdfOptions,
    state: Any,
    figure_spec: dict[str, Any],
    page: PrintedPage,
    root: Path,
) -> tuple[str, str]:
    # Laid out at CSS resolution to the column, so a label drawn at the
    # body's points is the body's size on the page.
    column_px = page.content_width_px
    width = figure_width_px(figure_spec, column_px, CSS_PIXELS_PER_INCH)
    aspect = figure_aspect(figure_spec)
    # A figure taller than the page leaves it is drawn narrower, to that height: drawn, not
    # shrunk, so its labels stay the body's size. (It can't break across pages.)
    max_height = page.figure_max_height_px
    if max_height is not None and width * aspect > max_height:
        width = max(1, int(max_height / aspect))
    height = int(width * aspect)
    relative = f"{FIGURES_DIR}/{state.figure_view_id}.pdf"
    output_path = root / relative
    output_path.parent.mkdir(parents=True, exist_ok=True)
    render_figure_pdf(
        runtime,
        state.figure_id,
        output_path,
        figure_view_index=state.index,
        figure_view_actions=state.actions,
        parameter_values=dict(runtime.control_parameter_values),
        width=width,
        height=height,
        rasterize_above_points=figure_options.rasterize_above_points,
        raster_dpi=figure_options.raster_dpi,
    )
    # The column is the figure's 100%; a narrower figure is that share of
    # it, so it keeps its size relative to the page whatever the page is.
    percent = 100.0 * width / column_px
    return f"image({typst_string(relative)}, width: 100%)", f"{percent:.2f}%"


def _column_width_typst(kind: str, value: float | None) -> str:
    """A column's width as a Typst track size: auto, a length, or a fraction of what is left."""

    match kind:
        case "mm":
            return f"{value:g}mm"
        case "share":
            return f"{value:g}fr"
    return "auto"


def _cell_typst(value: str) -> str:
    """A cell's text, with each line of a multi-line value set on a line of its own."""

    # In Typst markup a newline is only a space; a backslash before a space breaks the line.
    return " \\ ".join(typst_text(line) for line in value.split("\n"))


def _table_view_typst(runtime: LimelightRuntime, figure_spec: dict[str, Any]) -> str:
    table_view_spec = figure_spec["tableViewSpecs"][0]
    preview = runtime.table_preview(
        table_view_spec["data"],
        table_view_spec.get("columns"),
        limit=table_view_row_limit(table_view_spec),
        column_formats=table_view_column_formats(table_view_spec),
    )

    alignments = ", ".join(
        _alignment_typst(table_view_column_alignment(table_view_spec, preview, column_index))
        for column_index in range(len(preview.columns))
    )
    widths = ", ".join(
        _column_width_typst(*table_view_column_width(table_view_spec, column)) for column in preview.columns
    )
    header_styles = table_view_header_styles(table_view_spec)
    header = ", ".join(
        f"[#ll-table-header[{_styled(typst_text(header), header_styles)}]]" for header in (preview.headers or preview.columns)
    )
    cells = [
        f"[#ll-table-cell[{_styled(_cell_typst(value), table_view_cell_styles(table_view_spec, row_index, column_index))}]]"
        for row_index, row in enumerate(preview.rows)
        for column_index, value in enumerate(row)
    ]
    table = (
        f"#table(\n  columns: ({widths},),\n  align: ({alignments},),\n"
        f"  fill: (x, y) => if y == 0 {{ rgb(\"#f3f4f6\") }},\n"
        f"  table.header({header}),\n  "
        + ",\n  ".join(cells)
        + ",\n)"
    )
    if preview.truncated:
        table += (
            f"\n#ll-table-note[Showing {len(preview.rows)} of {preview.total_rows} rows\\.]"
        )
    return table


def _styled(markup: str, styles: set[str]) -> str:
    if "Bold" in styles:
        markup = f"#text(weight: 700)[{markup}]"
    if "Italic" in styles:
        markup = f"#emph[{markup}]"
    return markup


def _alignment_typst(alignment: str) -> str:
    return {"Left": "left", "Center": "center", "Right": "right"}[alignment]


def _notice_typst(message: str) -> str:
    return f"#ll-notice[{typst_text(message)}]"


def _font_paths(runtime: LimelightRuntime) -> list[str]:
    """Every directory holding one of the document's font files, for Typst to search."""

    directories = {
        str(face.path.parent)
        for font in runtime.fonts.values()
        for face in font.faces
        if face.path.is_file()
    }
    maths_font = MATHS_FONTS[runtime.typography.maths_font]
    if maths_font.path is not None:
        directories.add(str(maths_font.path.parent))
    return sorted(directories)


def write_story_pdf(
    runtime: LimelightRuntime,
    destination: Path,
    *,
    figure_options: FigurePdfOptions | None = None,
    on_figure_progress: Callable[[int, int], bool] | None = None,
    keep_source: Path | None = None,
) -> list[str]:
    """Write ``runtime``'s story to ``destination`` as a PDF.

    Returns what went wrong with each figure that could not be drawn (empty
    if every one was): the PDF is still written, with a notice in each such
    figure's place, so the caller decides whether that counts as a failure.

    ``keep_source``, when given, is a directory the Typst source and what it
    draws on are left in, for looking at how a document was set.
    """

    import typst

    with TemporaryDirectory(prefix="limelight-pdf-") as staging_directory:
        root = Path(staging_directory) if keep_source is None else Path(keep_source)
        root.mkdir(parents=True, exist_ok=True)
        figure_problems: list[str] = []
        source = build_story_typst(
            runtime, root, figure_options=figure_options, on_figure_progress=on_figure_progress,
            figure_problems=figure_problems,
        )
        source_path = root / STORY_SOURCE
        source_path.write_text(source, encoding="utf-8")

        destination.parent.mkdir(parents=True, exist_ok=True)
        start_time = runtime.timing.start()
        try:
            _, warnings = typst.compile_with_warnings(
                str(source_path),
                output=str(destination),
                root=str(root),
                font_paths=_font_paths(runtime),
                # The PDF's creation time: SOURCE_DATE_EPOCH (seconds since
                # 1970) when set, else 1970 itself, so the same story sets
                # the same bytes.
                timestamp=int(os.environ.get("SOURCE_DATE_EPOCH", "0")),
            )
        except typst.TypstError as error:
            raise PdfExportError(f"Typst could not set the story: {error}") from error
        for warning in warnings:
            logger.warning("Typst: %s", warning)
        runtime.timing.log("story.pdf.typst", start_time, [("path", str(destination))])
    return figure_problems


def default_pdf_path(package_path: Path) -> Path:
    return package_path.with_name(f"{package_path.stem}.pdf")


__all__ = [
    "DEFAULT_RASTERIZE_ABOVE_POINTS",
    "DEFAULT_RASTER_DPI",
    "FigurePdfOptions",
    "PdfExportError",
    "PrintedPage",
    "build_story_typst",
    "default_pdf_path",
    "is_story_text_block",
    "printed_page",
    "rasterize_large_artists",
    "write_story_pdf",
]
