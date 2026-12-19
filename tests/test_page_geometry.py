"""The page a story is laid out on, from the writer through to both renderers."""

from __future__ import annotations

import json
from pathlib import Path

from limelight.geometry import DEFAULT_BLOCK_GAP_MM, PageGeometry, StorySpacing
from limelight.app import (
    story_rhythm_css,
    story_run_edge_css,
)
from limelight.pdf_export import (
    FALLBACK_PAGE_WIDTH_MM,
    printed_page,
)
from limelight.reader import open_limelight
from limelight.writer import LimelightProject


def test_a_measured_page_keeps_its_millimetres() -> None:
    geometry = PageGeometry(210.0, 297.0, margin_lr_mm=20.0, margin_tb_mm=10.0)

    assert (geometry.width_mm, geometry.height_mm) == (210.0, 297.0)
    assert (geometry.margin_lr_mm, geometry.margin_tb_mm) == (20.0, 10.0)
    # The column is the page less the side margins; the top and bottom ones
    # do not narrow it.
    assert geometry.content_width_mm == 170.0


def test_a_viewport_width_and_continuous_height_have_no_measurement() -> None:
    geometry = PageGeometry.fluid()

    assert geometry.width_mm is None
    assert geometry.height_mm is None
    assert geometry.content_width_mm is None
    assert geometry.content_width_px(96) is None


def test_millimetres_become_pixels_at_the_screen_resolution() -> None:
    geometry = PageGeometry()

    # 180mm of column at 96 dots per inch.
    assert geometry.content_width_px(96) == 680
    assert geometry.content_width_px(192) == 1361
    assert geometry.margin_lr_px(96) == 57
    assert geometry.margin_tb_px(96) == 57


class _PageRuntime:
    def __init__(self, geometry: PageGeometry) -> None:
        self.page_geometry = geometry


def test_a_continuous_page_prints_as_one_long_sheet() -> None:
    page = printed_page(_PageRuntime(PageGeometry(170.0, None, 12.0, 8.0)))

    assert page.width_mm == 170.0
    assert page.height_mm is None
    assert page.content_width_mm == 146.0
    assert (page.margin_lr_mm, page.margin_tb_mm) == (12.0, 8.0)


def test_a_viewport_width_prints_on_a_real_page() -> None:
    # Paper has a size even when the screen does not.
    page = printed_page(_PageRuntime(PageGeometry(None, None, 15.0, 15.0)))

    assert page.width_mm == FALLBACK_PAGE_WIDTH_MM


def _built_page(tmp_path: Path, geometry: PageGeometry) -> tuple[PageGeometry, dict[str, object]]:
    """The page as the package's manifest reads back, and as its JSON says it."""
    project = LimelightProject(title="Page", authors=["Test"], page=geometry)
    project.set_story_markdown("# Page\n\nProse.\n", base_dir=tmp_path)
    package = tmp_path / "page.llf"
    project.write(package, overwrite=True)
    with open_limelight(package) as opened:
        return opened.manifest().story.page, json.loads(opened.manifest_bytes())["story"]["page"]


def test_the_writer_records_a_paged_document(tmp_path: Path) -> None:
    geometry = PageGeometry.paged(width_mm=148.0, height_mm=210.0, margin_lr_mm=12.0, margin_tb_mm=18.0)
    page, written = _built_page(tmp_path, geometry)

    assert page == geometry
    assert written == {"widthMm": 148, "heightMm": 210, "marginLrMm": 12, "marginTbMm": 18}


def test_the_writer_records_a_continuous_document(tmp_path: Path) -> None:
    page, written = _built_page(tmp_path, PageGeometry.continuous(width_mm=170.0))

    assert (page.width_mm, page.height_mm) == (170.0, None)
    # A page that runs as long as its content has no height.
    assert "heightMm" not in written


def test_the_writer_records_a_fluid_document(tmp_path: Path) -> None:
    page, written = _built_page(tmp_path, PageGeometry.fluid())

    assert (page.width_mm, page.height_mm) == (None, None)
    assert "widthMm" not in written and "heightMm" not in written


def test_a_project_that_says_nothing_is_paged_a4(tmp_path: Path) -> None:
    project = LimelightProject(title="Page", authors=["Test"])
    project.set_story_markdown("# Page\n\nProse.\n", base_dir=tmp_path)
    package = tmp_path / "default.limelight"
    project.write(package, overwrite=True)

    with open_limelight(package) as opened:
        page = opened.manifest().story.page

    assert (page.width_mm, page.height_mm) == (210.0, 297.0)


def test_a_project_that_says_nothing_has_the_default_spacing(tmp_path: Path) -> None:
    project = LimelightProject(title="Page", authors=["Test"])
    project.set_story_markdown("# Page\n\nProse.\n", base_dir=tmp_path)
    package = tmp_path / "default.limelight"
    project.write(package, overwrite=True)

    with open_limelight(package) as opened:
        spacing = opened.manifest().story.spacing

    assert spacing.block_gap_mm == DEFAULT_BLOCK_GAP_MM


def test_the_writer_records_the_story_spacing(tmp_path: Path) -> None:
    project = LimelightProject(
        title="Page",
        authors=["Test"],
        spacing=StorySpacing(
            block_gap_mm=2.0,
            figure_gap_mm=6.0,
            heading_gap_before_mm=7.0,
            heading_gap_after_mm=1.5,
        ),
    )
    project.set_story_markdown("# Page\n\nProse.\n", base_dir=tmp_path)
    package = tmp_path / "spaced.limelight"
    project.write(package, overwrite=True)

    with open_limelight(package) as opened:
        spacing = opened.manifest().story.spacing

    assert spacing == StorySpacing(2.0, 6.0, 7.0, 1.5)


def test_spacing_becomes_pixels_at_the_screen_resolution() -> None:
    spacing = StorySpacing(block_gap_mm=3.0, figure_gap_mm=4.5, heading_gap_before_mm=5.0, heading_gap_after_mm=2.0)

    assert spacing.block_gap_px(96) == 11
    assert spacing.figure_gap_px(96) == 17


def test_the_rhythm_stylesheet_spaces_every_kind_of_block() -> None:
    css = story_rhythm_css(StorySpacing(2.0, 6.0, 7.0, 1.5))

    # Prose, headings and figures each get their own gap, and a document's
    # outer edges get none.
    assert "p, ul, ol, pre, blockquote, table, hr, .math-display {\n  margin-top: 2mm;\n  margin-bottom: 2mm;" in css
    assert "h1, h2, h3, h4, h5, h6 {\n  margin-top: 7mm;\n  margin-bottom: 1.5mm;" in css
    assert "figure.limelight-figure, figure.limelight-story-figure {\n  margin-top: 6mm;\n  margin-bottom: 6mm;" in css
    assert "body > :first-child {\n  margin-top: 0;" in css
    assert "body > :last-child {\n  margin-bottom: 0;" in css


def test_a_run_of_prose_gives_its_edge_heading_and_figure_their_extra() -> None:
    css = story_run_edge_css(StorySpacing(2.0, 6.0, 7.0, 1.5))

    # The widget gap already supplies the block gap; only the difference is
    # added back inside the run.
    assert "body > h1:first-child, body > h2:first-child" in css
    assert "margin-top: 5mm;" in css
    assert "body > figure.limelight-story-figure:last-child {\n  margin-bottom: 4mm;" in css


def test_a_heading_gap_smaller_than_the_block_gap_adds_nothing_back() -> None:
    css = story_run_edge_css(StorySpacing(4.0, 4.0, 2.0, 1.0))

    assert "margin-top: 0mm;" in css


def test_the_gap_below_a_figure_is_the_one_above_unless_set() -> None:
    same = StorySpacing(2.0, 6.0, 7.0, 1.5)
    closer = StorySpacing(2.0, 6.0, 7.0, 1.5, figure_gap_after_mm=3.0)

    assert same.effective_figure_gap_after_mm == 6.0
    assert closer.effective_figure_gap_after_mm == 3.0
    assert "margin-top: 6mm;\n  margin-bottom: 3mm;" in story_rhythm_css(closer)
    assert "margin-bottom: 1mm;" in story_run_edge_css(closer)


def test_the_gap_below_a_figure_survives_being_written(tmp_path: Path) -> None:
    project = LimelightProject(
        title="t", authors=["tests"], spacing=StorySpacing(figure_gap_mm=6.0, figure_gap_after_mm=3.0)
    )
    project.set_story_markdown("Prose.\n", base_dir=tmp_path)

    manifest = open_limelight(project.write(tmp_path / "r.llf")).manifest()

    assert manifest.story.spacing.figure_gap_after_mm == 3.0
