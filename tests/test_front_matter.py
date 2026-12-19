"""The cover, contents and table of figures, from the writer to the PDF and the viewer."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from limelight import Figure, FrontMatter, LimelightProject, PageGeometry, array, csv_dataset
from limelight.app import LimelightRuntime
from limelight.pdf_export import PrintedPage, _front_matter_typst, printed_page
from limelight.reader import open_limelight
from conftest import view_of

EVERYTHING = FrontMatter(
    cover_page=True, table_of_contents=True, table_of_figures=True, cover_label="Report", cover_date="June 2026"
)
STORY = "# One\n\n@figure(f-view)\n\n## Two\n\n@figure(f-view)\n\n@figure(g-view)\n"


def _package(tmp_path: Path, front_matter: FrontMatter | None, **options) -> Path:
    project = LimelightProject(title="Title", authors=["A. Author"], front_matter=front_matter, **options)
    values = array([0.0, 1.0], dtype="double")
    project.add_dataset(csv_dataset(id="d", arrays={"x": values, "y": values}))
    project.add_figure(Figure.line(id="f", title="F", data="d", x="x", artists=["y"], caption="Short"))
    project.add_figure(Figure.line(id="g", title="G", data="d", x="x", artists=["y"]))
    project.add_figure_view(view_of(project, "f", id="f-view"))
    project.add_figure_view(view_of(project, "g", id="g-view"))
    project.set_story_markdown(STORY, base_dir=tmp_path)
    return project.write(tmp_path / "r.llf")


def test_a_report_without_front_matter_is_unchanged(tmp_path: Path) -> None:
    with open_limelight(_package(tmp_path, None)) as package:
        runtime = LimelightRuntime(package, package.manifest_json())

        assert not (runtime.show_cover_page or runtime.show_table_of_contents or runtime.show_table_of_figures)
        assert _front_matter_typst(runtime, printed_page(runtime)) == ""


def test_the_table_of_figures_lists_each_figure_once(tmp_path: Path) -> None:
    with open_limelight(_package(tmp_path, EVERYTHING)) as package:
        runtime = LimelightRuntime(package, package.manifest_json())

    assert [(entry.label, entry.number, entry.caption, entry.anchor) for entry in runtime.story_figure_entries] == [
        ("Figure", 1, "Short", "f-view"),
        ("Figure", 2, "G", "g-view"),
    ]


def test_a_cover_needs_no_subtitle(tmp_path: Path) -> None:
    # An optional field left out of the manifest is absent from it, not null.
    with open_limelight(_package(tmp_path, FrontMatter(cover_page=True))) as package:
        runtime = LimelightRuntime(package, package.manifest_json())

        assert "A. Author" in _front_matter_typst(runtime, printed_page(runtime))


def test_front_matter_takes_the_page_size_of_the_story(tmp_path: Path) -> None:
    with open_limelight(_package(tmp_path, EVERYTHING)) as package:
        runtime = LimelightRuntime(package, package.manifest_json())

    letter = _front_matter_typst(runtime, PrintedPage(215.9, 279.4, 15.0, 15.0))
    continuous = _front_matter_typst(runtime, PrintedPage(150.0, None, 15.0, 15.0))

    assert letter.count("#page(width: 215.9mm, height: 279.4mm") == 3
    assert continuous.count("#page(width: 150mm, height: 297mm") == 3


def test_the_pdf_opens_with_the_front_matter(tmp_path: Path) -> None:
    pytest.importorskip("typst")
    from limelight import cli
    from limelight.pdf_export import default_pdf_path

    package = _package(tmp_path, EVERYTHING, page=PageGeometry(width_mm=148.0, height_mm=210.0))

    assert cli.main(["pdf", str(package)]) == 0
    assert default_pdf_path(package).read_bytes().startswith(b"%PDF")


def test_the_viewer_opens_with_the_front_matter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qt_app = pytest.importorskip("limelight.qt_app")
    from PySide6.QtWidgets import QApplication, QPushButton

    application = QApplication.instance() or QApplication([])
    with open_limelight(_package(tmp_path, EVERYTHING)) as package:
        runtime = LimelightRuntime(package, package.manifest_json())
        panel = qt_app.StoryBlockPanel(runtime)
        try:
            panel.show_blocks(runtime.story_blocks, runtime.story_sections)
            pages = [panel._widget_at(index) for index in range(3)]
            one_page = pages[0].minimumHeight()
            requested: list[str] = []
            monkeypatch.setattr(panel, "_scroll_to_widget", lambda widget: requested.append(widget))
            for page in pages[1:]:
                for button in page.findChildren(QPushButton):
                    button.click()
            panel.show_blocks(runtime.story_blocks, runtime.story_sections)
            kept = [panel._widget_at(index) for index in range(3)]
            panel.set_zoom(2.0)
            zoomed_page = pages[0].minimumHeight()
        finally:
            panel.dispose()

    assert application is not None
    assert [type(page).__name__ for page in pages] == [
        "StoryCoverPagePanel",
        "StoryContentsPanel",
        "StoryFiguresPanel",
    ]
    # Two sections and two figures, each leading somewhere.
    assert len(requested) == 4 and None not in requested
    assert kept == pages
    assert zoomed_page == pytest.approx(2 * one_page, abs=1)


def _pdf_pages(pdf: Path) -> list[str]:
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext is not installed")
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True, text=True).stdout
    return text.split("\f")[:-1]


def _written_pdf(package: Path) -> list[str]:
    pytest.importorskip("typst")
    from limelight import cli
    from limelight.pdf_export import default_pdf_path

    assert cli.main(["pdf", str(package)]) == 0
    return _pdf_pages(default_pdf_path(package))


def test_the_pdf_lists_each_figure_on_the_page_it_starts(tmp_path: Path) -> None:
    from limelight.writer import TableViewSpec

    project = LimelightProject(
        title="Title", authors=["A. Author"], front_matter=EVERYTHING, page=PageGeometry(width_mm=148.0, height_mm=210.0)
    )
    rows = array([float(row) for row in range(120)], dtype="double")
    project.add_dataset(csv_dataset(id="d", arrays={"x": rows, "y": rows}))
    project.add_figure(Figure.line(id="f", title="F", data="d", x="x", artists=["y"], caption="Short"))
    project.add_figure(Figure(id="t", title="Long table", caption="Rows", table_views=[TableViewSpec(data="d")]))
    project.add_figure_view(view_of(project, "f", id="f-view"))
    project.add_figure_view(view_of(project, "t", id="t-view"))
    Image.new("RGB", (300, 150), (200, 50, 50)).save(tmp_path / "rig.png")
    prose = "Some prose to push the table down the page. " * 30
    project.set_story_markdown(
        f"# One\n\n{prose}\n\n@figure(t-view)\n\n## Two\n\n@figure(f-view)\n\n"
        '![Rig photo](rig.png "Rig")\n',
        base_dir=tmp_path,
    )

    pages = _written_pdf(project.write(tmp_path / "r.llf"))

    cover, contents, figures, *story = pages
    assert "Table of Figures" in figures
    listed = {
        match.group(1): int(match.group(2))
        for match in re.finditer(r"^\s*((?:Figure|Table) \d+\. \S+)\s+(\d+)\s*$", figures, flags=re.MULTILINE)
    }
    assert listed.keys() == {"Table 1. Rows", "Figure 1. Short", "Figure 2. Rig"}

    def first_page(text: str) -> int:
        return next(number for number, page in enumerate(story, start=1) if text in page)

    # The table runs over pages, and is listed on the one it starts on, not where its caption is.
    table_starts = first_page("Long table")
    assert first_page("Table 1. Rows") > table_starts
    assert listed["Table 1. Rows"] == table_starts
    assert listed["Figure 1. Short"] == first_page("Figure 1. Short")
    assert listed["Figure 2. Rig"] == first_page("Figure 2. Rig")


def test_an_empty_list_is_left_out_of_the_pdf_and_the_viewer(tmp_path: Path) -> None:
    project = LimelightProject(title="Only prose", authors=["A. Author"], front_matter=EVERYTHING)
    project.set_story_markdown("Just a paragraph of prose: no headings, no figures.\n", base_dir=tmp_path)
    package_path = project.write(tmp_path / "r.llf")

    pages = _written_pdf(package_path)

    assert len(pages) == 2
    assert "Only prose" in pages[0] and "Just a paragraph" in pages[1]
    assert not any("Contents" in page or "Table of Figures" in page for page in pages)

    qt_app = pytest.importorskip("limelight.qt_app")
    from PySide6.QtWidgets import QApplication

    application = QApplication.instance() or QApplication([])
    with open_limelight(package_path) as package:
        runtime = LimelightRuntime(package, package.manifest_json())
        panel = qt_app.StoryBlockPanel(runtime)
        try:
            front_matter = [spec[1][0].__name__ for spec in panel._front_matter_specs(runtime.story_sections)]
        finally:
            panel.dispose()

    assert application is not None
    assert front_matter == ["StoryCoverPagePanel"]
