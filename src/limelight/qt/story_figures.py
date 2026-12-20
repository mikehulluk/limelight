"""A figure or table in the story, drawn to a static image off the GUI thread."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Sequence

import pfig
from pfig.mpl.source import (
    figure_aspect,
    figure_width_px,
)
from PySide6.QtCore import (
    QEvent,
    QObject,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QPalette,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLabel,
    QMenu,
    QSizePolicy,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ..figure_render import render_figure_view_png
from ..runtime import (
    CSS_PIXELS_PER_INCH,
    LimelightRuntime,
)
from .common import qfont_for
from .figures import InteractiveFigureViewPanel, parameter_signature
from .tables import STORY_TABLE_MAX_PX, is_table_view_figure, populate_table_widget

logger = logging.getLogger(__name__)


StaticFigureViewKey = tuple[str, int | None, str, tuple[tuple[str, str], ...], int, int, float]


@dataclass(frozen=True)
class StaticFigureViewRenderResult:
    request_id: int
    key: StaticFigureViewKey
    figure_id: str
    width: int
    height: int
    png_bytes: bytes
    error: str | None = None
    # Wall time of the render itself on the worker, excluding queueing.
    render_ms: float = 0.0


class StaticFigureViewRenderSignals(QObject):
    finished = Signal(object)


class StaticFigureViewRenderTask(QRunnable):
    def __init__(
        self,
        *,
        request_id: int,
        key: StaticFigureViewKey,
        runtime: LimelightRuntime,
        figure_id: str,
        figure_number: int | None,
        figure_view_actions: Sequence[pfig.Action],
        parameter_values: dict[str, Any],
        width: int,
        height: int,
        layout_dpi: float,
    ) -> None:
        super().__init__()
        self.request_id = request_id
        self.key = key
        self.runtime = runtime
        self.figure_id = figure_id
        self.figure_number = figure_number
        self.figure_view_actions = tuple(figure_view_actions)
        self.parameter_values = dict(parameter_values)
        self.width = width
        self.height = height
        self.layout_dpi = layout_dpi
        self.signals = StaticFigureViewRenderSignals()

    def run(self) -> None:
        render_start = self.runtime.timing.start()
        try:
            png_bytes = render_figure_view_png(
                self.runtime,
                self.figure_id,
                figure_view_actions=self.figure_view_actions,
                parameter_values=self.parameter_values,
                width=self.width,
                height=self.height,
                layout_dpi=self.layout_dpi,
            )
            render_ms = (self.runtime.timing.start() - render_start) * 1000.0
            self.runtime.timing.log(
                "story.static_figure_view.worker_render",
                render_start,
                [("figure", self.figure_id), ("size", f"{self.width}x{self.height}")],
            )
            result = StaticFigureViewRenderResult(
                request_id=self.request_id,
                key=self.key,
                figure_id=self.figure_id,
                width=self.width,
                height=self.height,
                png_bytes=png_bytes,
                render_ms=render_ms,
            )
        except Exception as error:
            logger.exception("Static figure view render worker failed for %s", self.figure_id)
            result = StaticFigureViewRenderResult(
                request_id=self.request_id,
                key=self.key,
                figure_id=self.figure_id,
                width=self.width,
                height=self.height,
                png_bytes=b"",
                error=str(error),
            )
        try:
            self.signals.finished.emit(result)
        except RuntimeError:
            # The panel this was rendering for went away while it ran, which
            # happens when the story is rebuilt or the window closes mid-render.
            logger.debug("Render finished after its panel went away")


def _static_figure_view_key(
    figure_id: str,
    *,
    figure_number: int | None = None,
    figure_view_actions: Sequence[pfig.Action],
    parameter_signature: tuple[tuple[str, str], ...],
    width: int,
    height: int,
    layout_dpi: float,
) -> StaticFigureViewKey:
    return (
        figure_id,
        figure_number,
        _figure_view_actions_signature(figure_view_actions),
        parameter_signature,
        width,
        height,
        layout_dpi,
    )


def _figure_view_actions_signature(actions: Sequence[pfig.Action]) -> str:
    # pfig's model is frozen dataclasses of tuples: its repr says it whole.
    return repr(tuple(actions))


# A width change smaller than this, since the last render, keeps that render
# scaled rather than starting another (see StoryFigureViewPanel.resizeEvent).
_RERENDER_WIDTH_THRESHOLD_PX = 8


class StoryFigureViewPanel(QWidget):
    def __init__(
        self,
        runtime: LimelightRuntime,
        *,
        image_cache: dict[StaticFigureViewKey, QPixmap],
        worker_pool: QThreadPool,
        on_parameter_changed: Callable[[], None] | None = None,
        on_popout_requested: Callable[
            [str, int | None, Sequence[pfig.Action]],
            None,
        ]
        | None = None,
        on_render_state: "Callable[[StoryFigureViewPanel, bool], None] | None" = None,
    ) -> None:
        super().__init__()
        self.runtime = runtime
        self.image_cache = image_cache
        self.worker_pool = worker_pool
        self.on_parameter_changed = on_parameter_changed
        self.on_popout_requested = on_popout_requested
        self.on_render_state = on_render_state
        self.figure_id: str | None = None
        self.figure_number: int | None = None
        self.figure_view_actions: tuple[pfig.Action, ...] = ()
        self.mode = "static"
        self._active = True
        self._render_request_id = 0
        self._pending_key: StaticFigureViewKey | None = None
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.render_timer = QTimer(self)
        self.render_timer.setSingleShot(True)
        self.render_timer.timeout.connect(self._render_static_image)

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        layout = self._layout
        self._zoom = 1.0
        # A table has no drawn-in title the way a plot does, so it gets one
        # above it; the caption below is where every figure's number goes.
        self.heading = QLabel()
        self.heading.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.heading.setWordWrap(True)
        self.heading.hide()
        layout.addWidget(self.heading)
        self.image_label = QLabel("Rendering figure...")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setMinimumSize(0, 280)
        self.image_label.setMinimumHeight(280)
        self.image_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.image_label.setStyleSheet("color: #5f6368; background: #ffffff;")
        layout.addWidget(self.image_label)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.hide()
        layout.addWidget(self.table)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.TextFormat.RichText)
        self.caption.setWordWrap(True)
        self.caption.setStyleSheet("color: #3c4043; background: #ffffff;")
        self.caption.hide()
        layout.addWidget(self.caption)
        # Render status, under the figure: "Rendering…" while a render is
        # out, and in debug mode what the last one cost and where it came
        # from. Hidden otherwise, so the story reads as a document.
        self.render_status = QLabel()
        self.render_status.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.render_status.setStyleSheet("color: #9aa0a6; background: #ffffff;")
        self.render_status.hide()
        layout.addWidget(self.render_status)
        self._render_started_at: float | None = None
        self._rendered_width: int | None = None
        self._apply_caption_zoom()
        self.plot_panel: InteractiveFigureViewPanel | None = None

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.image_label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.image_label.customContextMenuRequested.connect(self._show_context_menu_at_label)
        # A double-click on the static figure opens it in its own window; an
        # explored figure keeps its clicks for the matplotlib canvas.
        self.image_label.installEventFilter(self)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu_at_table)

    def set_figure(
        self,
        figure_id: str,
        *,
        figure_number: int | None = None,
        figure_view_actions: Sequence[pfig.Action],
    ) -> None:
        self.figure_id = figure_id
        self.figure_number = figure_number
        self.figure_view_actions = tuple(figure_view_actions)
        figure_model = self.runtime.figure_model(figure_id)
        caption = (
            self.runtime.figure_view_caption_markup(figure_id, number=figure_number)
            if figure_model is not None
            else ""
        )
        self.caption.setText(caption)
        self.caption.setVisible(bool(caption))
        if figure_model is not None and is_table_view_figure(figure_model):
            self.heading.setText(figure_model.title)
            self.heading.show()
            self._show_table(figure_model)
            return
        self.heading.hide()
        self._show_static()
        self._schedule_static_render(0)

    def set_zoom(self, factor: float) -> None:
        """Show the figure at the zoom the story is shown at.

        The plot is redrawn at the zoomed resolution; a page whose width
        does not zoom gets no resize to prompt that, so it is asked for here.
        """

        if factor == self._zoom:
            return
        self._zoom = factor
        self._apply_caption_zoom()
        if self.mode == "static" and self.figure_id is not None:
            self._schedule_static_render(200)

    def _apply_caption_zoom(self) -> None:
        # The stylesheet's caption: 0.86 of the 14px story text, 0.4em above.
        # The plot itself is rendered to the zoomed column, so it follows on
        # its own.
        typography = self.runtime.typography
        fonts = self.runtime.fonts
        self.caption.setFont(qfont_for(typography.caption, fonts, self._zoom))
        self.caption.setContentsMargins(0, round(5 * self._zoom), 0, 0)
        self.render_status.setFont(qfont_for(typography.table_note, fonts, self._zoom))
        self.heading.setFont(qfont_for(typography.table_heading, fonts, self._zoom))
        if self.mode == "table" and self.figure_id is not None:
            figure_model = self.runtime.figure_model(self.figure_id)
            if figure_model is not None:
                self._show_table(figure_model)
        self.heading.setContentsMargins(0, 0, 0, round(5 * self._zoom))

    def set_gap_padding(self, top_pixels: int, bottom_pixels: int) -> None:
        """Pad the figure above and below, beyond the gap the story gives every block."""

        margins = self._layout.contentsMargins()
        if margins.top() != top_pixels or margins.bottom() != bottom_pixels:
            self._layout.setContentsMargins(0, top_pixels, 0, bottom_pixels)

    def redraw(self) -> None:
        if self.mode == "interactive":
            if self.plot_panel is not None:
                self.plot_panel.redraw()
            return

        if self.mode == "table":
            figure_model = self.runtime.figure_model(self.figure_id)
            if figure_model is not None:
                self._show_table(figure_model)
            return

        self._schedule_static_render(0)

    def dispose(self) -> None:
        self._active = False
        self._render_request_id += 1
        self.render_timer.stop()
        self._report_render_state(False)
        if self.plot_panel is not None:
            self.plot_panel.dispose()
            self.plot_panel.deleteLater()
            self.plot_panel = None

    def contextMenuEvent(self, event: Any) -> None:
        self._show_context_menu(event.globalPos())

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self.mode != "static" or self.figure_id is None:
            return
        # Only a change of WIDTH calls for a new render: the figure's size
        # follows the column's width alone. A height-only resize is what our
        # own setFixedHeight after each render produces, and re-rendering on
        # it made every render schedule the next. And a width that has moved
        # by only a few pixels since the last render (the scrollbar settling,
        # a rounding of the page's margins) keeps that render, scaled, rather
        # than re-rendering at a size the layout may move away from again.
        old_width = event.oldSize().width()
        new_width = event.size().width()
        if new_width == old_width and old_width >= 0:
            return
        self._fit_placeholder()
        if self._rendered_width is not None and abs(self._static_size()[0] - self._rendered_width) < _RERENDER_WIDTH_THRESHOLD_PX:
            return
        self._schedule_static_render(200)

    def _static_size(self) -> tuple[int, int]:
        """The pixels a static render of this figure fills, at the current width."""

        figure_model = self.runtime.figure_model(self.figure_id)
        column = max(320, self.width())
        width = figure_width_px(figure_model, column, CSS_PIXELS_PER_INCH * self._zoom)
        return width, max(1, int(width * figure_aspect(figure_model)))

    def _fit_placeholder(self) -> None:
        """Take the size the next render will have, showing the last one scaled.

        The story is then laid out once, now, and the figure sharpens when
        the render lands, rather than the column shifting again under the
        reader when it does.
        """

        width, height = self._static_size()
        current = self.image_label.pixmap()
        if current is not None and not current.isNull() and current.width() != width:
            self.image_label.setPixmap(
                current.scaled(
                    width,
                    height,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        self.image_label.setFixedHeight(height)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if (
            watched is self.image_label
            and event.type() == QEvent.Type.MouseButtonDblClick
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._popout()
            return True
        return super().eventFilter(watched, event)

    def _show_context_menu_at_label(self, position: Any) -> None:
        self._show_context_menu(self.image_label.mapToGlobal(position))

    def _show_context_menu(self, global_position: Any) -> None:
        if self.figure_id is None:
            return

        menu = QMenu(self)
        popout_action = QAction("Open Window", self)
        popout_action.triggered.connect(self._popout)
        menu.addAction(popout_action)
        if self.mode == "interactive":
            unexplore_action = QAction("Unexplore", self)
            unexplore_action.triggered.connect(self._show_static)
            menu.addAction(unexplore_action)
        elif self.mode != "table":
            explore_action = QAction("Explore Here", self)
            explore_action.triggered.connect(self._explore_inline)
            menu.addAction(explore_action)
        menu.exec(global_position)

    def _show_context_menu_at_table(self, position: Any) -> None:
        self._show_context_menu(self.table.mapToGlobal(position))

    def _popout(self) -> None:
        if self.figure_id is None or self.on_popout_requested is None:
            return
        self.on_popout_requested(
            self.figure_id,
            self.figure_number,
            self.figure_view_actions,
        )

    def _explore_inline(self) -> None:
        if self.figure_id is None:
            return
        if self.plot_panel is None:
            self.plot_panel = InteractiveFigureViewPanel(self.runtime, on_parameter_changed=self.on_parameter_changed)
            # The page is white whatever the desktop theme, and matplotlib
            # colours its toolbar icons for the background its palette
            # claims: on a dark theme that is white icons, invisible here. A
            # toolbar's background role is Button, so that is the colour the
            # check reads; Window is what the rest of the panel shows.
            palette = self.plot_panel.toolbar.palette()
            for role in (QPalette.ColorRole.Button, QPalette.ColorRole.Window, QPalette.ColorRole.Base):
                palette.setColor(role, QColor("#ffffff"))
            for role in (QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
                palette.setColor(role, QColor("#202124"))
            self.plot_panel.toolbar.setPalette(palette)
            self.plot_panel.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.plot_panel.customContextMenuRequested.connect(self._show_context_menu_at_plot_panel)
            self.plot_panel.canvas.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.plot_panel.canvas.customContextMenuRequested.connect(self._show_context_menu_at_canvas)
            # Above the caption, which stays the last thing in the figure.
            self._layout.insertWidget(self._layout.indexOf(self.caption), self.plot_panel)
        self.mode = "interactive"
        self.render_timer.stop()
        self.image_label.hide()
        self.plot_panel.show()
        self.plot_panel.show_figure(
            self.figure_id,
            figure_number=self.figure_number,
            figure_view_actions=self.figure_view_actions,
        )

    def _show_context_menu_at_plot_panel(self, position: Any) -> None:
        if self.plot_panel is not None:
            self._show_context_menu(self.plot_panel.mapToGlobal(position))

    def _show_context_menu_at_canvas(self, position: Any) -> None:
        if self.plot_panel is not None:
            self._show_context_menu(self.plot_panel.canvas.mapToGlobal(position))

    def _show_static(self) -> None:
        self.mode = "static"
        if self.plot_panel is not None:
            self.plot_panel.hide()
        self.table.hide()
        self.image_label.show()

    def _show_table(self, figure_model: pfig.Figure) -> None:
        self.mode = "table"
        self.render_timer.stop()
        if self.plot_panel is not None:
            self.plot_panel.hide()
        self.image_label.hide()
        table_view_spec = figure_model.table
        preview = self.runtime.table_view_preview(table_view_spec)
        populate_table_widget(self.table, preview, table_view_spec, runtime=self.runtime, zoom=self._zoom)
        # In the scrolling story a table shows all its rows, up to a screenful;
        # a longer one scrolls inside itself from there.
        _, content_height = self.table._ll_column_sizer.content_size()
        self.table.setMinimumHeight(min(content_height, STORY_TABLE_MAX_PX))
        self.table.show()

    def _schedule_static_render(self, delay_ms: int) -> None:
        if not self._active:
            return
        self.render_timer.start(delay_ms)

    def _render_static_image(self) -> None:
        if not self._active or self.figure_id is None or self.mode != "static":
            return

        width, height = self._static_size()
        layout_dpi = CSS_PIXELS_PER_INCH * self._zoom
        parameters = parameter_signature(self.runtime)
        key = _static_figure_view_key(
            self.figure_id,
            figure_number=self.figure_number,
            figure_view_actions=self.figure_view_actions,
            parameter_signature=parameters,
            width=width,
            height=height,
            layout_dpi=layout_dpi,
        )
        pixmap = self.image_cache.get(key)
        if pixmap is not None:
            self.runtime.timing.log(
                "story.static_figure_view.cache_hit",
                self.runtime.timing.start(),
                [("figure", self.figure_id)],
            )
            self._apply_static_pixmap(pixmap)
            self._show_render_status(f"Cached render {pixmap.width()}×{pixmap.height()}")
            return

        cache_start_time = self.runtime.timing.start()
        self._render_request_id += 1
        self._pending_key = key
        self._render_started_at = cache_start_time
        current_pixmap = self.image_label.pixmap()
        if current_pixmap is None or current_pixmap.isNull():
            self.image_label.setText("Rendering figure...")
        self._show_render_status("Rendering…")
        self._report_render_state(True)
        task = StaticFigureViewRenderTask(
            request_id=self._render_request_id,
            key=key,
            runtime=self.runtime,
            figure_id=self.figure_id,
            figure_number=self.figure_number,
            figure_view_actions=self.figure_view_actions,
            parameter_values=dict(self.runtime.control_parameter_values),
            width=width,
            height=height,
            layout_dpi=layout_dpi,
        )
        task.signals.finished.connect(self._apply_static_render_result)
        self.worker_pool.start(task)
        self.runtime.timing.log(
            "story.static_figure_view.cache_miss",
            cache_start_time,
            [("figure", self.figure_id)],
        )

    def _report_render_state(self, rendering: bool) -> None:
        if self.on_render_state is not None:
            self.on_render_state(self, rendering)

    def _apply_static_render_result(self, result: object) -> None:
        if not isinstance(result, StaticFigureViewRenderResult):
            return
        if result.request_id != self._render_request_id:
            # Superseded by a later request, which reports for itself.
            return
        self._report_render_state(False)
        if not self._active or self.mode != "static":
            return
        if result.key != self._pending_key:
            return
        if result.error is not None:
            self.image_label.setText(f"Could not render figure: {result.error}")
            self.image_label.setFixedHeight(280)
            self._show_render_status(f"Render failed: {result.error}", force=True)
            return

        pixmap = QPixmap()
        pixmap.loadFromData(result.png_bytes, "PNG")
        if pixmap.isNull():
            self.image_label.setText("Could not render figure image")
            self.image_label.setFixedHeight(280)
            self._show_render_status("Render produced no image", force=True)
            return

        self.image_cache[result.key] = pixmap
        self._apply_static_pixmap(pixmap)
        total_ms = (
            (self.runtime.timing.start() - self._render_started_at) * 1000.0
            if self._render_started_at is not None
            else 0.0
        )
        self.runtime.timing.log(
            "story.static_figure_view.rendered",
            self._render_started_at if self._render_started_at is not None else self.runtime.timing.start(),
            [("figure", self.figure_id), ("size", f"{result.width}x{result.height}"),
             ("render_ms", f"{result.render_ms:.1f}")],
        )
        self._show_render_status(
            f"Rendered {result.width}×{result.height} in {result.render_ms:.0f} ms "
            f"({total_ms:.0f} ms with queueing)"
        )

    def _apply_static_pixmap(self, pixmap: QPixmap) -> None:
        self.image_label.setPixmap(pixmap)
        self.image_label.setFixedHeight(pixmap.height())
        self._rendered_width = pixmap.width()
        self.updateGeometry()

    def _show_render_status(self, text: str, *, force: bool = False) -> None:
        """The status line under the figure: while rendering always, and the
        result only in debug mode (or when it is an error)."""

        pending = text.startswith("Rendering")
        if pending or force or self.runtime.debug_ui:
            self.render_status.setText(text)
            self.render_status.show()
        else:
            self.render_status.hide()
