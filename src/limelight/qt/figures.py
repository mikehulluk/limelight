"""Interactive figures: the zoomable panel and the window a figure pops out into."""

from __future__ import annotations

import logging
from typing import Any, Callable, Sequence

import numpy as np
import figo
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure as MatplotlibFigure
from figo.mpl.drawing import HOVER_PIXEL_THRESHOLD_SQ, HoverPoint, format_hover_x, render_figure_view
from figo.mpl.source import (
    figure_aspect,
    figure_width_px,
)
from PySide6.QtCore import (
    QSignalBlocker,
    Qt,
)
from PySide6.QtGui import (
    QAction,
    QCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSlider,
    QTableWidget,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ..runtime import (
    CSS_PIXELS_PER_INCH,
    LimelightRuntime,
    figure_controls,
)
from .common import application_icon
from .tables import is_table_view_figure, populate_table_widget

logger = logging.getLogger(__name__)


def parameter_signature(runtime: LimelightRuntime) -> tuple[tuple[str, str], ...]:
    # Debug mode draws extra onto the figure, so a cached render is only good
    # for the mode it was made in; it rides along in the signature.
    return tuple(
        sorted(
            (str(parameter_id), str(value))
            for parameter_id, value in runtime.control_parameter_values.items()
        )
    ) + ((" debug", str(runtime.debug_ui)),)


def figure_of(runtime: LimelightRuntime, *, figure: str | None, view: str | None) -> tuple[str | None, int | None]:
    """The figure a view (by id) is of, and the view's number; or a figure
    as written (by id), which has no number. Give one or neither."""
    if view is None:
        return figure, None
    figure_id, _ = runtime.figure_view_by_id(view)
    return figure_id, runtime.figure_view_number(view)


class FigureViewWindow(QMainWindow):
    """A figure in a window of its own: one of its views (`view`, by id),
    or the figure as written (`figure`, by id)."""

    def __init__(
        self,
        runtime: LimelightRuntime,
        *,
        figure: str | None = None,
        view: str | None = None,
        on_closed: Callable[[str, str | None], None],
        on_parameter_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.runtime = runtime
        figure_id, self.figure_number = figure_of(runtime, figure=figure, view=view)
        assert figure_id is not None
        self.figure_id = figure_id
        self.view_id = view
        self._on_closed = on_closed
        self.setWindowIcon(application_icon())

        figure_model = self.runtime.figures[figure_id].figure
        title = self.runtime.figure_view_heading(figure_id, number=self.figure_number)
        self.setWindowTitle(f"{title} - Limelight")

        content = QWidget()
        layout = QVBoxLayout(content)

        self.heading = QLabel(title)
        self.heading.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(self.heading)

        self.figure_view_panel = InteractiveFigureViewPanel(runtime, on_parameter_changed=on_parameter_changed)
        layout.addWidget(self.figure_view_panel, stretch=1)

        caption = QLabel(figure_model.caption or "")
        caption.setWordWrap(True)
        layout.addWidget(caption)

        self.setCentralWidget(content)
        self.figure_view_panel.show_figure(figure=figure, view=view)
        self._open_at_figure_size()

    def _open_at_figure_size(self) -> None:
        """Size the window to the figure, shrunk to fit the screen if it must.

        adjustSize() would cap at two thirds of the screen and let the layout
        squash the canvas; scaling the whole hint keeps the figure's shape.
        """

        hint = self.sizeHint()
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            self.resize(hint)
            return
        available = screen.availableGeometry()
        scale = min(1.0, 0.9 * available.width() / max(1, hint.width()), 0.9 * available.height() / max(1, hint.height()))
        self.resize(int(hint.width() * scale), int(hint.height() * scale))

    def closeEvent(self, event: Any) -> None:
        self.figure_view_panel.dispose()
        self._on_closed(self.figure_id, self.view_id)
        super().closeEvent(event)

    def redraw(self) -> None:
        self.figure_view_panel.redraw()


def _figure_natural_size_px(runtime: LimelightRuntime, figure_model: figo.Figure | None) -> tuple[int, int]:
    """The pixels a figure is drawn at on a story column at screen resolution."""
    column = runtime.page_geometry.content_width_px(CSS_PIXELS_PER_INCH) or int(7.2 * CSS_PIXELS_PER_INCH)
    width = figure_width_px(figure_model, column, CSS_PIXELS_PER_INCH)
    return width, max(1, int(width * figure_aspect(figure_model)))


class InteractiveFigureViewPanel(QWidget):
    def __init__(self, runtime: LimelightRuntime, *, on_parameter_changed: Callable[[], None] | None = None) -> None:
        super().__init__()
        self.runtime = runtime
        self.on_parameter_changed = on_parameter_changed
        # What it shows: the figure, and the view of it by id (None for the
        # figure as written).
        self.figure_id: str | None = None
        self.view_id: str | None = None
        self.parameter_signature: tuple[tuple[str, str], ...] = ()
        self._zoom_syncs: list[Any] = []
        self._hover_points: list[HoverPoint] = []

        layout = QVBoxLayout(self)
        self.controls_container = QWidget()
        self.controls_layout = QHBoxLayout(self.controls_container)
        self.controls_layout.setContentsMargins(0, 0, 0, 0)
        self.controls_layout.setSpacing(8)
        self.controls_container.hide()
        layout.addWidget(self.controls_container)
        self.figure = MatplotlibFigure(constrained_layout=True)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.mpl_connect("motion_notify_event", self._on_hover)
        self.canvas.mpl_connect("figure_leave_event", lambda _event: QToolTip.hideText())
        self.toolbar = NavigationToolbar2QT(self.canvas, self)
        # The same debug mode as View > Debug Mode, reachable from the plot.
        self.toolbar.addSeparator()
        self.debug_action = QAction("Debug", self)
        self.debug_action.setCheckable(True)
        self.debug_action.setToolTip("Debug mode: show samples per bucket and render times")
        self.debug_action.setChecked(runtime.debug_ui)
        self.debug_action.toggled.connect(self._toggle_debug_ui)
        self.toolbar.addAction(self.debug_action)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas, stretch=1)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.hide()
        layout.addWidget(self.table, stretch=1)

    def show_figure(self, *, figure: str | None = None, view: str | None = None) -> None:
        """Show a view (`view`, by id) or a figure as written (`figure`, by id); neither shows nothing."""
        figure_id, _ = figure_of(self.runtime, figure=figure, view=view)
        if (
            self.figure_id == figure_id
            and self.view_id == view
            and self.parameter_signature == self._parameter_signature()
        ):
            return
        self.figure_id = figure_id
        self.view_id = view
        self.redraw()

    def _toggle_debug_ui(self, enabled: bool) -> None:
        if self.runtime.debug_ui == bool(enabled):
            return
        self.runtime.debug_ui = bool(enabled)
        # Every view redraws from the flag; the document window, if there is
        # one, hears of it through on_parameter_changed like a control change.
        if self.on_parameter_changed is not None:
            self.on_parameter_changed()
        else:
            self.redraw()

    def redraw(self) -> None:
        start_time = self.runtime.timing.start()
        self.parameter_signature = self._parameter_signature()
        if self.debug_action.isChecked() != self.runtime.debug_ui:
            self.debug_action.setChecked(self.runtime.debug_ui)
        update_states = [
            (self, self.updatesEnabled()),
            (self.controls_container, self.controls_container.updatesEnabled()),
            (self.canvas, self.canvas.updatesEnabled()),
        ]
        for widget, _ in update_states:
            widget.setUpdatesEnabled(False)
        try:
            self._redraw_contents()
        finally:
            for widget, enabled in reversed(update_states):
                widget.setUpdatesEnabled(enabled)
        self.canvas.draw_idle()
        self.runtime.timing.log(
            "plot.redraw",
            start_time,
            [("figure", self.figure_id or "None")],
        )

    def _parameter_signature(self) -> tuple[tuple[str, str], ...]:
        return parameter_signature(self.runtime)

    def _redraw_contents(self) -> None:
        self._disconnect_zoom_syncs()
        self._hover_points = []
        QToolTip.hideText()
        self._clear_controls()
        self.controls_container.hide()

        figure_model = self.runtime.figure_model(self.figure_id)
        if figure_model is not None:
            self._show_controls(figure_controls(figure_model))

        if figure_model is not None and is_table_view_figure(figure_model):
            self.toolbar.hide()
            self.canvas.hide()
            table_view_spec = figure_model.table
            preview = self.runtime.table_view_preview(table_view_spec)
            populate_table_widget(self.table, preview, table_view_spec, runtime=self.runtime)
            self.table.show()
            return

        self.table.hide()
        self.toolbar.show()
        self.canvas.show()
        # The canvas grows with its window; this is the size it asks for, and
        # so what a pop-out opens at: the figure's own, as the story draws it.
        if figure_model is not None:
            width, height = _figure_natural_size_px(self.runtime, figure_model)
            self.figure.set_size_inches(width / CSS_PIXELS_PER_INCH, height / CSS_PIXELS_PER_INCH, forward=True)
            self.canvas.updateGeometry()
        if self.figure_id is None:
            self.figure.clear()
            axes = self.figure.add_subplot(111)
            axes.text(0.5, 0.5, "No figure selected", ha="center", va="center",
                      fontproperties=self.runtime.figure_text().body)
            axes.set_axis_off()
            return
        render_figure_view(
            self.runtime,
            self.figure,
            figure=self.figure_id if self.view_id is None else None,
            view=self.view_id,
            zoom_syncs=self._zoom_syncs,
            hover_sink=self._hover_points,
        )

    def _disconnect_zoom_syncs(self) -> None:
        for zoom_sync in self._zoom_syncs:
            zoom_sync.close()
        self._zoom_syncs = []

    def _on_hover(self, event: Any) -> None:
        if event.inaxes is None or event.x is None or event.y is None:
            QToolTip.hideText()
            return

        candidates = [point for point in self._hover_points if point.axes is event.inaxes]
        if not candidates:
            QToolTip.hideText()
            return

        best_point: HoverPoint | None = None
        best_index = -1
        best_distance_sq = float("inf")
        for point in candidates:
            if point.x.size == 0:
                continue
            display = point.axes.transData.transform(np.column_stack([point.x, point.y]))
            distances_sq = (display[:, 0] - event.x) ** 2 + (display[:, 1] - event.y) ** 2
            if np.isnan(distances_sq).all():
                continue
            index = int(np.nanargmin(distances_sq))
            distance_sq = float(distances_sq[index])
            if distance_sq < best_distance_sq:
                best_distance_sq = distance_sq
                best_point = point
                best_index = index

        if best_point is None or best_distance_sq > HOVER_PIXEL_THRESHOLD_SQ:
            QToolTip.hideText()
            return

        x_value = float(best_point.x[best_index])
        y_value = float(best_point.y[best_index])
        x_display = format_hover_x(x_value, best_point.x_categories, best_point.x_time)
        y_category = best_point.y_categories.label(y_value) if best_point.y_categories is not None else None
        y_display = y_category if y_category is not None else f"{y_value:.4g}"
        text = f"{best_point.label}\nx: {x_display}\ny: {y_display}"
        QToolTip.showText(QCursor.pos(), text, self.canvas)

    def dispose(self) -> None:
        self._disconnect_zoom_syncs()
        self._hover_points = []
        QToolTip.hideText()

    def _show_controls(self, form_specs: Sequence[figo.Form]) -> None:
        self._clear_controls()

        rendered_any = False
        for form_spec in form_specs:
            if form_spec.title:
                title_label = QLabel(form_spec.title)
                font = title_label.font()
                font.setBold(True)
                title_label.setFont(font)
                self.controls_layout.addWidget(title_label)
                rendered_any = True
            for control in form_spec.controls:
                if self._show_control(control):
                    rendered_any = True

        if rendered_any:
            self.controls_layout.addStretch(1)
        self.controls_container.setVisible(rendered_any)

    def _show_control(self, control: figo.Control) -> bool:
        parameter_id = control.parameter
        parameter = self.runtime.control_parameters.get(parameter_id)
        if parameter is None:
            return False
        kind = parameter.KIND
        label = QLabel(control.label or parameter.label or parameter_id)

        if kind == "discrete":
            combo = QComboBox()
            for option in parameter.options:
                combo.addItem(option.label or option.value, option.value)

            current_value = self.runtime.control_parameter_value(parameter_id)
            current_index = combo.findData(current_value)
            if current_index >= 0:
                blocker = QSignalBlocker(combo)
                combo.setCurrentIndex(current_index)
                del blocker

            combo.currentIndexChanged.connect(
                lambda index, control_combo=combo, selected_parameter=parameter_id: self._dropdown_changed(
                    selected_parameter,
                    control_combo.itemData(index),
                )
            )
            self.controls_layout.addWidget(label)
            self.controls_layout.addWidget(combo)
            return True

        if kind in ("integer", "float"):
            minimum, maximum = parameter.min, parameter.max
            current_value = self.runtime.control_parameter_value(parameter_id)

            slider = QSlider(Qt.Horizontal)
            value_label = QLabel()
            row = QHBoxLayout()
            row.addWidget(slider)
            row.addWidget(value_label)
            row_container = QWidget()
            row_container.setLayout(row)

            if kind == "integer":
                slider.setRange(int(minimum), int(maximum))
                current = int(current_value)
                blocker = QSignalBlocker(slider)
                slider.setValue(current)
                del blocker
                value_label.setText(str(current))

                def _integer_slider_changed(
                    value: int, value_label: QLabel = value_label, selected_parameter: str = parameter_id
                ) -> None:
                    value_label.setText(str(value))
                    self._slider_changed(selected_parameter, value)

                slider.valueChanged.connect(_integer_slider_changed)
            else:
                lower_f, upper_f = float(minimum), float(maximum)
                steps = 1000

                def _step_to_value(step: int, lower_f: float = lower_f, upper_f: float = upper_f) -> float:
                    return lower_f + (step / steps) * (upper_f - lower_f) if upper_f > lower_f else lower_f

                def _value_to_step(value: float, lower_f: float = lower_f, upper_f: float = upper_f) -> int:
                    return round((value - lower_f) / (upper_f - lower_f) * steps) if upper_f > lower_f else 0

                slider.setRange(0, steps)
                current_f = float(current_value)
                blocker = QSignalBlocker(slider)
                slider.setValue(_value_to_step(current_f))
                del blocker
                value_label.setText(f"{current_f:.3g}")

                def _float_slider_changed(
                    step: int,
                    value_label: QLabel = value_label,
                    selected_parameter: str = parameter_id,
                    to_value: Any = _step_to_value,
                ) -> None:
                    value = to_value(step)
                    value_label.setText(f"{value:.3g}")
                    self._slider_changed(selected_parameter, value)

                slider.valueChanged.connect(_float_slider_changed)

            self.controls_layout.addWidget(label)
            self.controls_layout.addWidget(row_container)
            return True

        return False

    def _clear_controls(self) -> None:
        while self.controls_layout.count():
            item = self.controls_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _dropdown_changed(self, parameter_id: str, value: Any) -> None:
        if value is None:
            return
        try:
            changed = self.runtime.set_control_parameter_value(parameter_id, str(value))
        except (KeyError, ValueError) as error:
            logger.exception("Invalid dropdown value for parameter %s", parameter_id)
            QMessageBox.warning(self, "Invalid Control Value", str(error))
            return
        if not changed:
            return
        logger.info("Parameter %s set to %s", parameter_id, value)
        if self.on_parameter_changed is not None:
            self.on_parameter_changed()
        else:
            self.redraw()

    def _slider_changed(self, parameter_id: str, value: Any) -> None:
        try:
            changed = self.runtime.set_control_parameter_value(parameter_id, value)
        except (KeyError, ValueError) as error:
            logger.exception("Invalid slider value for parameter %s", parameter_id)
            QMessageBox.warning(self, "Invalid Control Value", str(error))
            return
        if not changed:
            return
        logger.info("Parameter %s set to %s", parameter_id, value)
        if self.on_parameter_changed is not None:
            self.on_parameter_changed()
        else:
            self.redraw()
