"""The story tab's document: front matter, then the story's blocks of prose and figures."""

from __future__ import annotations

import functools
from typing import Any, Callable, Mapping, Sequence

import pfig
from PySide6.QtCore import (
    QPoint,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..geometry import DEFAULT_PAGE_HEIGHT_MM, MM_PER_INCH
from ..pdf_export import (
    COVER_ACCENT_COLOUR,
    COVER_BACKGROUND,
    COVER_DATE_COLOUR,
    COVER_TEXT_COLOUR,
    COVER_TITLE_COLOUR,
)
from ..runtime import (
    LimelightRuntime,
    StoryFigureEntry,
)
from ..story_markdown import StorySection, story_image_references
from .common import STORY_ZOOM_STEPS, zoom_direction_of_wheel
from .story_figures import StaticFigureViewKey, StoryFigureViewPanel
from .story_text import StoryTextPanel


class StoryPageCanvas(QWidget):
    """The sheet a story's blocks sit on.

    Each run of prose and each figure is a widget of its own, white where it
    draws, so without this the gaps between them and the margins around them
    show the scroll area through. The page is painted here, the width the
    story asks for, so the column reads as one sheet with the space around
    it, the way a PDF viewer shows a page.
    """

    def __init__(self) -> None:
        super().__init__()
        self._page_left = 0
        self._page_width = 0

    def set_page(self, left: int, width: int) -> None:
        if (left, width) == (self._page_left, self._page_width):
            return
        self._page_left = left
        self._page_width = width
        self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.fillRect(self._page_left, 0, self._page_width, self.height(), Qt.GlobalColor.white)
        painter.end()
        super().paintEvent(event)


class StoryFrontMatterPanel(QWidget):
    """A page before the story: its text at the story's zoom, at least a page high."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        # Each widget with its size in points at no zoom, and the rest of its style.
        self._styled: list[tuple[QWidget, float, str]] = []
        self._zoom = 1.0

    def _add(self, widget: QWidget, size_pt: float, style: str) -> None:
        self._styled.append((widget, size_pt, style))
        self._style(widget, size_pt, style)
        self._layout.addWidget(widget)

    def _add_text(self, text: str, size_pt: float, style: str) -> None:
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        self._add(label, size_pt, style)

    def _add_link(self, text: str, indent: int, on_clicked: Callable[[], None]) -> None:
        # An ampersand in a button's text is otherwise its shortcut.
        button = QPushButton(text.replace("&", "&&"))
        button.setFlat(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False: on_clicked())
        self._add(
            button,
            10.0,
            f"color: {COVER_ACCENT_COLOUR}; text-align: left; border: 0; padding: 4px; padding-left: {4 + indent}px;",
        )

    def _style(self, widget: QWidget, size_pt: float, style: str) -> None:
        widget.setStyleSheet(f"font-size: {size_pt * self._zoom:g}pt; {style}")

    def set_zoom(self, factor: float) -> None:
        if factor == self._zoom:
            return
        self._zoom = factor
        for styled in self._styled:
            self._style(*styled)

    def set_page_height(self, height: int) -> None:
        self.setMinimumHeight(height)


class StoryCoverPagePanel(StoryFrontMatterPanel):
    def __init__(self, runtime: LimelightRuntime) -> None:
        super().__init__()
        manifest = runtime.manifest
        # By name, so that the labels on the cover do not take its border.
        self.setObjectName("storyCoverPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(
            f"#storyCoverPage {{ background: {COVER_BACKGROUND}; border-top: 8px solid {COVER_ACCENT_COLOUR}; }}"
        )
        self._layout.setContentsMargins(32, 64, 32, 32)
        self._layout.setSpacing(16)
        if runtime.cover_label is not None:
            self._add_text(
                runtime.cover_label.upper(), 10.0, f"color: {COVER_ACCENT_COLOUR}; font-weight: 700; letter-spacing: 1px;"
            )
        self._add_text(runtime.project_title, 31.0, f"color: {COVER_TITLE_COLOUR}; font-weight: 700;")
        if manifest.subtitle is not None:
            self._add_text(manifest.subtitle, 18.0, f"color: {COVER_TEXT_COLOUR};")
        if manifest.authors:
            self._add_text(", ".join(manifest.authors), 12.0, f"color: {COVER_TEXT_COLOUR};")
        if runtime.cover_date is not None:
            self._add_text(runtime.cover_date, 10.0, f"color: {COVER_DATE_COLOUR};")
        self._layout.addStretch(1)


class StoryContentsPanel(StoryFrontMatterPanel):
    def __init__(self, sections: Sequence[StorySection], on_section_requested: Callable[[str], None]) -> None:
        super().__init__()
        self._add_text("Contents", 24.0, f"color: {COVER_TITLE_COLOUR}; font-weight: 700;")
        self._layout.addSpacing(12)
        for section in sections:
            self._add_link(
                section.title, max(0, (section.level - 1) * 18), functools.partial(on_section_requested, section.id)
            )
        self._layout.addStretch(1)


class StoryFiguresPanel(StoryFrontMatterPanel):
    def __init__(self, entries: Sequence[StoryFigureEntry], on_figure_requested: Callable[[str], None]) -> None:
        super().__init__()
        self._add_text("Table of Figures", 24.0, f"color: {COVER_TITLE_COLOUR}; font-weight: 700;")
        self._layout.addSpacing(12)
        for entry in entries:
            self._add_link(
                entry.text,
                0,
                functools.partial(on_figure_requested, entry.anchor),
            )
        self._layout.addStretch(1)


class StoryBlockPanel(QScrollArea):
    zoomChanged = Signal(float)
    # (done, total) of the figures in the current render burst; total == done
    # once the burst is over.
    renderProgress = Signal(int, int)

    def __init__(
        self,
        runtime: LimelightRuntime,
        *,
        on_parameter_changed: Callable[[], None] | None = None,
        on_popout_requested: Callable[
            [str, Sequence[str], Sequence[str], Sequence[pfig.Action]],
            None,
        ]
        | None = None,
    ) -> None:
        super().__init__()
        self.runtime = runtime
        self.on_parameter_changed = on_parameter_changed
        self.on_popout_requested = on_popout_requested
        self.image_cache: dict[StaticFigureViewKey, QPixmap] = {}
        self.markdown_pool = QThreadPool(self)
        self.markdown_pool.setMaxThreadCount(2)
        self.figure_pool = QThreadPool(self)
        self.figure_pool.setMaxThreadCount(1)
        self._disposed = False
        self._rendering_panels: set[int] = set()
        self._render_burst_total = 0
        self.setWidgetResizable(True)
        # The vertical scrollbar is always there. A figure's height follows
        # the column's width, so when the scrollbar came and went as needed,
        # the column could be caught between two states: with the bar the
        # column is narrower, its figures shorter, and the page short enough
        # not to need the bar; without it the page is too tall again. Qt
        # resolves each state inside the resize that caused the other, and
        # the recursion overflows the stack. With the bar fixed, the column's
        # width does not depend on the page's height.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)

        self.content = StoryPageCanvas()
        self.layout = QVBoxLayout(self.content)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self._applied_page: tuple[int, int, int, int, float] | None = None
        self._zoom = 1.0
        # The gap between widgets is the story's block gap, set with the page
        # in _apply_page_geometry, and each run of prose ends flush (see
        # story_run_edge_css), so a paragraph break and a widget boundary are
        # the same size: the space a reader sees does not depend on whether a
        # figure interrupts.
        self.setWidget(self.content)
        self._section_widgets: dict[str, QWidget] = {}
        # Cross-reference targets: a figure view id, or an image asset id, to
        # the widget holding it.
        self._anchor_widgets: dict[str, QWidget] = {}

    def show_blocks(
        self,
        blocks: Sequence[Any],
        sections: Sequence[StorySection] = (),
    ) -> None:
        if self._disposed:
            return

        self.markdown_pool.clear()
        self.figure_pool.clear()

        start_time = self.runtime.timing.start()
        update_states = [
            (self, self.updatesEnabled()),
            (self.viewport(), self.viewport().updatesEnabled()),
            (self.content, self.content.updatesEnabled()),
        ]
        for widget, _ in update_states:
            widget.setUpdatesEnabled(False)

        self._apply_page_geometry()
        section_by_block_index = {
            section.block_index: section
            for section in sections
        }
        specs = self._front_matter_specs(sections) + self._block_specs(blocks, section_by_block_index)
        self._section_widgets = {}
        self._anchor_widgets = {}
        rendered_any = False
        try:
            self._discard_layout_items_from(len(specs))

            for index, (kind, payload) in enumerate(specs):
                widget = self._widget_at(index)
                if kind == "front-matter":
                    panel_class, make_panel = payload
                    if not isinstance(widget, panel_class):
                        widget = self._replace_widget_at(index, make_panel())
                    widget.set_zoom(self._zoom)
                    widget.set_page_height(self._front_matter_page_height_px())
                    rendered_any = True
                    continue

                if kind == "text":
                    if not isinstance(widget, StoryTextPanel):
                        widget = self._replace_widget_at(
                            index,
                            StoryTextPanel(self.runtime, self.markdown_pool),
                        )
                        widget.anchorRequested.connect(self.scroll_to_anchor)
                        widget.zoomRequested.connect(self._on_zoom_requested)
                    widget.set_zoom(self._zoom)
                    first_block_index, text_payload = payload
                    widget.set_blocks(text_payload)
                    section = section_by_block_index.get(first_block_index)
                    if section is not None:
                        self._section_widgets[section.id] = widget
                    for block in text_payload:
                        self._record_image_anchors(block, widget)
                    rendered_any = rendered_any or not widget.isHidden()
                    continue

                if not isinstance(widget, StoryFigureViewPanel):
                    widget = self._replace_widget_at(
                        index,
                        StoryFigureViewPanel(
                            self.runtime,
                            image_cache=self.image_cache,
                            on_render_state=self._on_panel_render_state,
                            worker_pool=self.figure_pool,
                            on_parameter_changed=self.on_parameter_changed,
                            on_popout_requested=self.on_popout_requested,
                        ),
                    )
                widget.set_figure(
                    payload[1].figure_id,
                    figure_number=payload[1].number,
                    figure_view_actions=payload[1].actions,
                )
                widget.set_zoom(self._zoom)
                widget.set_gap_padding(*self._figure_gap_padding_px())
                section = section_by_block_index.get(payload[0])
                if section is not None:
                    self._section_widgets[section.id] = widget
                self._anchor_widgets[payload[1].figure_view_id] = widget
                rendered_any = True

            self.layout.addStretch(1)
            self.setVisible(rendered_any)
        finally:
            for widget, enabled in reversed(update_states):
                widget.setUpdatesEnabled(enabled)
            self.content.update()
            self.viewport().update()
            self.runtime.timing.log(
                "story.blocks.render",
                start_time,
                [
                    ("blocks", len(blocks)),
                    ("widgets", len(specs)),
                    ("rendered", rendered_any),
                ],
            )

    def _on_panel_render_state(self, panel: "StoryFigureViewPanel", rendering: bool) -> None:
        """A figure panel's render went out (True) or came back (False)."""

        if self._disposed:
            return
        key = id(panel)
        if rendering:
            if not self._rendering_panels:
                self._render_burst_total = 0
            if key not in self._rendering_panels:
                self._rendering_panels.add(key)
                self._render_burst_total += 1
        else:
            self._rendering_panels.discard(key)
        total = self._render_burst_total
        self.renderProgress.emit(total - len(self._rendering_panels), total)

    def redraw_figures(self) -> None:
        if self._disposed:
            return

        for index in range(self.layout.count()):
            widget = self.layout.itemAt(index).widget()
            if isinstance(widget, StoryFigureViewPanel):
                widget.redraw()

    def refresh_page_geometry(self) -> None:
        """Re-lay the story out after its page changed."""

        if self._disposed:
            return
        self._applied_page = None
        self._apply_page_geometry()

    def _dots_per_inch(self) -> float:
        # Zooming a document makes everything bigger, the column included, so
        # it is the same page seen closer rather than the same pixels reflowed.
        return float(self.logicalDpiX()) * self._zoom

    def _figure_gap_padding_px(self) -> tuple[int, int]:
        """What a figure adds above and below itself, beyond the widget gap."""

        spacing = self.runtime.story_spacing
        dots_per_inch = self._dots_per_inch()
        top = max(0, spacing.figure_gap_px(dots_per_inch) - spacing.block_gap_px(dots_per_inch))
        bottom = max(0, spacing.figure_gap_after_px(dots_per_inch) - spacing.block_gap_px(dots_per_inch))
        return top, bottom

    def _front_matter_specs(self, sections: Sequence[StorySection]) -> list[tuple[str, Any]]:
        """The pages before the story, each as its class and what makes one."""

        runtime = self.runtime
        # The same depth as the printed contents.
        listed = [section for section in sections if section.level <= 3]
        specs: list[tuple[str, Any]] = []
        if runtime.show_cover_page:
            specs.append(("front-matter", (StoryCoverPagePanel, lambda: StoryCoverPagePanel(runtime))))
        if runtime.show_table_of_contents and listed:
            specs.append(
                ("front-matter", (StoryContentsPanel, lambda: StoryContentsPanel(listed, self.scroll_to_section)))
            )
        if runtime.show_table_of_figures and runtime.story_figure_entries:
            specs.append(
                (
                    "front-matter",
                    (
                        StoryFiguresPanel,
                        lambda: StoryFiguresPanel(runtime.story_figure_entries, self.scroll_to_anchor),
                    ),
                )
            )
        return specs

    def _front_matter_page_height_px(self) -> int:
        geometry = self.runtime.page_geometry
        height_mm = DEFAULT_PAGE_HEIGHT_MM if geometry.height_mm is None else geometry.height_mm
        content_mm = max(1.0, height_mm - 2 * geometry.margin_tb_mm)
        return int(round(content_mm / MM_PER_INCH * self._dots_per_inch()))

    def _apply_page_geometry(self) -> None:
        """Lay the story out on the page its manifest asks for.

        The page width caps the column and centres it; the page margins are
        the space around the content, and the block gap the space between
        its widgets. All are applied to the block layout rather than to the
        story stylesheet, so a figure sits in the same column, the same
        distance from the prose above it, as a paragraph would - a
        stylesheet only reaches the text.
        """

        if self._disposed:
            return

        geometry = self.runtime.page_geometry
        dots_per_inch = self._dots_per_inch()
        available = self.viewport().width()

        if geometry.width_mm is not None:
            # A page with a size keeps it. Zooming scales the page rather than
            # reflowing the text into whatever the window happens to be, so the
            # line breaks a reader is looking at do not move; if the page no
            # longer fits, the story scrolls sideways, as a PDF would.
            page_width = int(round(geometry.width_mm / MM_PER_INCH * dots_per_inch))
            self.content.setMinimumWidth(page_width)
        else:
            page_width = available
            self.content.setMinimumWidth(0)

        outer = max(0, (available - page_width) // 2)
        self.content.set_page(outer, page_width)
        side = outer + geometry.margin_lr_px(dots_per_inch)
        top = geometry.margin_tb_px(dots_per_inch)
        gap = self.runtime.story_spacing.block_gap_px(dots_per_inch)
        applied = (side, top, gap, available, self._zoom)
        if self._applied_page == applied:
            return

        self._applied_page = applied
        self.layout.setContentsMargins(side, top, side, top)
        self.layout.setSpacing(gap)
        figure_padding = self._figure_gap_padding_px()
        for index in range(self.layout.count()):
            widget = self.layout.itemAt(index).widget()
            if isinstance(widget, StoryFigureViewPanel):
                widget.set_gap_padding(*figure_padding)
            elif isinstance(widget, StoryFrontMatterPanel):
                widget.set_page_height(self._front_matter_page_height_px())

    def resizeEvent(self, event: Any) -> None:
        # Everything below runs on widgets this panel owns, and a disposed
        # panel is one whose widgets are about to be, or have already been,
        # destroyed by the tab holding it being replaced.
        if self._disposed:
            return
        super().resizeEvent(event)
        self._apply_page_geometry()

    def zoom_by(self, direction: int) -> None:
        """Step the story's zoom, or reset it when ``direction`` is zero."""

        self._on_zoom_requested(direction)

    @property
    def zoom(self) -> float:
        return self._zoom

    def wheelEvent(self, event: Any) -> None:
        """Ctrl+wheel anywhere in the story zooms it; a plain wheel scrolls.

        Text blocks catch this in their own web view, which would otherwise
        zoom just that block; a figure's image, a caption and the space
        between blocks let the wheel through to here. A figure in Explore
        mode is the exception: its matplotlib canvas keeps every wheel event
        for itself, so the story does not zoom out from under a plot being
        worked on.
        """

        direction = zoom_direction_of_wheel(event)
        if direction is None:
            super().wheelEvent(event)
            return
        self._on_zoom_requested(direction)
        event.accept()

    def _on_zoom_requested(self, direction: int) -> None:
        if self._disposed:
            return
        if direction == 0:
            self.set_zoom(1.0)
            return
        steps = STORY_ZOOM_STEPS
        # Snap to the nearest step, then move one, so a zoom from an odd
        # starting point still lands somewhere sensible.
        current = min(range(len(steps)), key=lambda i: abs(steps[i] - self._zoom))
        self.set_zoom(steps[max(0, min(len(steps) - 1, current + direction))])

    def set_zoom(self, factor: float) -> None:
        """Show the whole story at ``factor``, blocks and figures alike."""

        if self._disposed or factor == self._zoom:
            return

        # The same page seen closer keeps the reader in the same place on it:
        # how far down they were is a fraction of the whole, and stays so.
        bar = self.verticalScrollBar()
        fraction = bar.value() / bar.maximum() if bar.maximum() > 0 else 0.0

        self._zoom = factor
        self.zoomChanged.emit(factor)
        for index in range(self.layout.count()):
            widget = self.layout.itemAt(index).widget()
            if isinstance(widget, (StoryTextPanel, StoryFigureViewPanel, StoryFrontMatterPanel)):
                widget.set_zoom(factor)
        # The column is measured against a zoomed resolution, and the figures
        # are rendered to the column, so they follow.
        self._apply_page_geometry()

        def restore_place() -> None:
            if not self._disposed:
                bar.setValue(int(round(fraction * bar.maximum())))

        # The blocks have taken their zoomed sizes, and the layout catches up
        # once control returns to the event loop.
        self.layout.activate()
        restore_place()
        QTimer.singleShot(0, restore_place)

    def scroll_to_section(self, section_id: str) -> None:
        self._scroll_to_widget(self._section_widgets.get(section_id))

    def scroll_to_anchor(self, anchor: str) -> None:
        """Bring a cross-reference target into view.

        An anchor on an image resolves to the run of prose containing it,
        because that whole run is one widget, so the scroll lands at the top of
        that run rather than exactly on the image.
        """

        self._scroll_to_widget(self._anchor_widgets.get(anchor))

    def _scroll_to_widget(self, widget: QWidget | None) -> None:
        """Scroll so the widget starts at the top of the viewport.

        A section heading jumped to from the outline should read as the start
        of the page, not merely be somewhere on screen, which is all
        ``ensureWidgetVisible`` guarantees.
        """
        if widget is None or self._disposed:
            return

        def scroll() -> None:
            # Deferred, so the story may have been replaced by the time it runs.
            if self._disposed:
                return
            top = widget.mapTo(self.content, QPoint(0, 0)).y()
            self.verticalScrollBar().setValue(max(0, top - 12))

        QTimer.singleShot(0, scroll)

    def _record_image_anchors(self, block: Any, widget: QWidget) -> None:
        if not (isinstance(block, dict) and block.get("markdown")):
            return
        for reference in story_image_references(str(block["markdown"])):
            anchor = self.runtime.image_anchor(reference.src)
            if anchor is not None:
                self._anchor_widgets[anchor] = widget

    @staticmethod
    def _is_text_block(block: Any) -> bool:
        return isinstance(block, str) or (
            isinstance(block, dict) and bool(block.get("markdown"))
        )

    def _block_specs(
        self,
        blocks: Sequence[Any],
        section_by_block_index: Mapping[int, StorySection],
    ) -> list[tuple[str, Any]]:
        """Group the blocks into one widget per figure or run of prose.

        A run of prose is cut at every section heading, so each section has a
        widget of its own to scroll to; otherwise headings that follow prose
        rather than a figure would be buried mid-widget and unreachable from
        the outline.
        """
        specs: list[tuple[str, Any]] = []
        text_blocks: list[tuple[int, Any]] = []

        def flush_text_blocks() -> None:
            nonlocal text_blocks
            if text_blocks:
                specs.append(("text", (text_blocks[0][0], [block for _, block in text_blocks])))
                text_blocks = []

        for index, block in enumerate(blocks):
            if self._is_text_block(block):
                if index in section_by_block_index:
                    flush_text_blocks()
                text_blocks.append((index, block))
                continue

            figure_view_state = self.runtime.figure_view_state(block)
            if figure_view_state is not None:
                flush_text_blocks()
                specs.append(("figure", (index, figure_view_state)))

        flush_text_blocks()
        return specs

    def _widget_at(self, index: int) -> QWidget | None:
        if index >= self.layout.count():
            return None
        return self.layout.itemAt(index).widget()

    def _replace_widget_at(self, index: int, new_widget: QWidget) -> QWidget:
        if index < self.layout.count():
            item = self.layout.takeAt(index)
            old_widget = item.widget()
            if old_widget is not None:
                self._dispose_widget(old_widget)
        self.layout.insertWidget(index, new_widget)
        return new_widget

    def _discard_layout_items_from(self, index: int) -> None:
        while self.layout.count() > index:
            item = self.layout.takeAt(index)
            widget = item.widget()
            if widget is not None:
                self._dispose_widget(widget)

    @staticmethod
    def _dispose_widget(widget: QWidget) -> None:
        if isinstance(widget, StoryTextPanel):
            widget.dispose()
        if isinstance(widget, StoryFigureViewPanel):
            widget.dispose()
        widget.deleteLater()

    def dispose(self) -> None:
        if self._disposed:
            return

        self._disposed = True
        while self.layout.count():
            item = self.layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                self._dispose_widget(widget)
        self.markdown_pool.clear()
        self.figure_pool.clear()
        self.markdown_pool.waitForDone()
        self.figure_pool.waitForDone()
