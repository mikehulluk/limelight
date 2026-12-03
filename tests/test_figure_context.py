"""FigureContext: what a figure renders against before there is a project (incremental-building.md)."""

from __future__ import annotations

import dataclasses

import pytest

import limelight
from limelight.typography import Typography
from limelight.writer import (
    DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI,
    FigureContext,
    LimelightProject,
    PageGeometry,
)


def test_the_default_is_an_a4_page_the_built_in_typography_and_150_dpi() -> None:
    context = FigureContext.default()
    assert context == FigureContext()
    assert context.page == PageGeometry()
    assert (context.page.width_mm, context.page.height_mm) == (210.0, 297.0)
    assert context.typography == Typography()
    assert context.preview_dpi == DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI == 150


def test_from_project_takes_the_projects_page_and_typography() -> None:
    page = PageGeometry.continuous(width_mm=160.0)
    typography = Typography(line_height=1.6)
    project = LimelightProject(title="t", authors=["Test"], page=page, typography=typography)
    context = FigureContext.from_project(project)
    assert context.page == page
    assert context.typography == typography
    assert context.preview_dpi == DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI


def test_from_a_default_project_is_the_default() -> None:
    assert FigureContext.from_project(LimelightProject(title="t", authors=["Test"])) == FigureContext.default()


def test_the_draft_watermark_is_on_however_the_context_is_made() -> None:
    assert FigureContext.default().draft_watermark is True
    assert FigureContext.from_project(LimelightProject(title="t", authors=["Test"])).draft_watermark is True
    assert dataclasses.replace(FigureContext.default(), draft_watermark=False).draft_watermark is False


def test_a_context_is_plain_immutable_data() -> None:
    context = FigureContext.default()
    with pytest.raises(dataclasses.FrozenInstanceError):
        context.preview_dpi = 300  # type: ignore[misc]
    assert hash(context) == hash(FigureContext())


@pytest.mark.parametrize("dpi", [0, -10])
def test_the_preview_dpi_must_be_positive(dpi: int) -> None:
    with pytest.raises(ValueError, match="preview_dpi"):
        FigureContext(preview_dpi=dpi)


def test_it_is_exported_from_the_package() -> None:
    assert limelight.FigureContext is FigureContext
    assert limelight.DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI == 150
