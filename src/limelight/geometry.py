"""The page a story is laid out on: the one place its numbers live.

The writer, the runtime, the story view and the PDF exporter all reason
about the same page, so its defaults are defined once here. Anything that
sizes to millimetres imports from this module rather than restating a number.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MM_PER_INCH = 25.4

# A4, with the margins the PDF exporter has always used.
DEFAULT_PAGE_WIDTH_MM = 210.0
DEFAULT_PAGE_HEIGHT_MM = 297.0
DEFAULT_PAGE_MARGIN_MM = 15.0

# The column's default rhythm.
DEFAULT_BLOCK_GAP_MM = 3.0
DEFAULT_FIGURE_GAP_MM = 4.5
DEFAULT_HEADING_GAP_BEFORE_MM = 5.0
DEFAULT_HEADING_GAP_AFTER_MM = 2.0


def mm_to_px(millimetres: float, dots_per_inch: float) -> int:
    return int(round(millimetres / MM_PER_INCH * dots_per_inch))


@dataclass(frozen=True)
class PageGeometry:
    """The page a story is laid out on.

    ``width_mm`` and ``height_mm`` describe the whole page with the margins
    inside them, so A4 is 210 by 297 with a 15mm ``margin_lr_mm`` and a 180mm
    text column. ``margin_lr_mm`` is the space either side of the column and
    ``margin_tb_mm`` the space above and below it. ``None`` means "not a
    physical measurement": a width fills whatever the document is shown in,
    and a height runs as long as the content.
    """

    width_mm: float | None = DEFAULT_PAGE_WIDTH_MM
    height_mm: float | None = DEFAULT_PAGE_HEIGHT_MM
    margin_lr_mm: float = DEFAULT_PAGE_MARGIN_MM
    margin_tb_mm: float = DEFAULT_PAGE_MARGIN_MM

    @classmethod
    def paged(
        cls,
        *,
        width_mm: float = DEFAULT_PAGE_WIDTH_MM,
        height_mm: float = DEFAULT_PAGE_HEIGHT_MM,
        margin_lr_mm: float = DEFAULT_PAGE_MARGIN_MM,
        margin_tb_mm: float = DEFAULT_PAGE_MARGIN_MM,
    ) -> "PageGeometry":
        """A page of a fixed size, broken across pages like A4."""

        return cls(
            width_mm=width_mm,
            height_mm=height_mm,
            margin_lr_mm=margin_lr_mm,
            margin_tb_mm=margin_tb_mm,
        )

    @classmethod
    def continuous(
        cls,
        *,
        width_mm: float = DEFAULT_PAGE_WIDTH_MM,
        margin_lr_mm: float = DEFAULT_PAGE_MARGIN_MM,
        margin_tb_mm: float = DEFAULT_PAGE_MARGIN_MM,
    ) -> "PageGeometry":
        """A fixed column that runs as long as the content."""

        return cls(
            width_mm=width_mm,
            height_mm=None,
            margin_lr_mm=margin_lr_mm,
            margin_tb_mm=margin_tb_mm,
        )

    @classmethod
    def fluid(
        cls,
        *,
        margin_lr_mm: float = DEFAULT_PAGE_MARGIN_MM,
        margin_tb_mm: float = DEFAULT_PAGE_MARGIN_MM,
    ) -> "PageGeometry":
        """Fills whatever it is shown in, and runs as long as the content."""

        return cls(
            width_mm=None,
            height_mm=None,
            margin_lr_mm=margin_lr_mm,
            margin_tb_mm=margin_tb_mm,
        )

    @classmethod
    def from_manifest(cls, page: dict[str, Any]) -> "PageGeometry":
        """The page as the manifest's story says it. A union alternative
        arrives as its payload, or as its own name when it carries none: a
        measurement is a number, and its absence a string."""
        return cls(
            width_mm=None if isinstance(page["width"], str) else float(page["width"]),
            height_mm=None if isinstance(page["height"], str) else float(page["height"]),
            margin_lr_mm=float(page["marginLR"]),
            margin_tb_mm=float(page["marginTB"]),
        )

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


@dataclass(frozen=True)
class StorySpacing:
    """The vertical rhythm of the column: how far apart its blocks sit.

    All in millimetres, like the page. Each gap is the whole distance between
    the two blocks it separates. ``block_gap_mm`` separates consecutive blocks
    of prose; ``figure_gap_mm`` sits above a figure, whether a figure view or
    a story image, and ``figure_gap_after_mm`` below it (``figure_gap_mm``
    again when unset); ``heading_gap_before_mm`` and ``heading_gap_after_mm``
    sit either side of a heading.
    """

    block_gap_mm: float = DEFAULT_BLOCK_GAP_MM
    figure_gap_mm: float = DEFAULT_FIGURE_GAP_MM
    heading_gap_before_mm: float = DEFAULT_HEADING_GAP_BEFORE_MM
    heading_gap_after_mm: float = DEFAULT_HEADING_GAP_AFTER_MM
    figure_gap_after_mm: float | None = None

    @classmethod
    def from_manifest(cls, spacing: dict[str, Any]) -> "StorySpacing":
        figure_gap_after = spacing.get("figureGapAfter")
        return cls(
            block_gap_mm=float(spacing["blockGap"]),
            figure_gap_mm=float(spacing["figureGap"]),
            heading_gap_before_mm=float(spacing["headingGapBefore"]),
            heading_gap_after_mm=float(spacing["headingGapAfter"]),
            figure_gap_after_mm=None if figure_gap_after is None else float(figure_gap_after),
        )

    def block_gap_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.block_gap_mm, dots_per_inch)

    def figure_gap_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.figure_gap_mm, dots_per_inch)

    def figure_gap_after_px(self, dots_per_inch: float) -> int:
        return mm_to_px(self.effective_figure_gap_after_mm, dots_per_inch)

    @property
    def effective_figure_gap_after_mm(self) -> float:
        return self.figure_gap_mm if self.figure_gap_after_mm is None else self.figure_gap_after_mm
