"""Tables: filling a QTableWidget from a table view, sizing its columns, and the table window."""

from __future__ import annotations

import logging
from typing import Any, Callable, Sequence

import pfig
import seriessource as ss
from pfig.mpl.source import (
    TablePreview,
    table_view_cell_styles,
    table_view_column_alignment,
    table_view_column_width,
    table_view_header_styles,
)
from PySide6.QtCore import (
    QEvent,
    QObject,
    QRect,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPalette,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..errors import LimelightError
from ..runtime import (
    LimelightRuntime,
)
from .common import application_icon, qfont_for

logger = logging.getLogger(__name__)


_QT_ALIGNMENT = {
    "left": Qt.AlignLeft | Qt.AlignVCenter,
    "center": Qt.AlignCenter,
    "right": Qt.AlignRight | Qt.AlignVCenter,
}


def _qt_font(styles: set[str], base: QFont | None = None) -> QFont:
    font = QFont(base) if base is not None else QFont()
    if "bold" in styles:
        font.setBold(True)
    if "italic" in styles:
        font.setItalic(True)
    return font


_QWIDGETSIZE_MAX = 16777215  # Qt's QWIDGETSIZE_MAX: no maximum
# How tall a table in the story grows before it scrolls inside itself.
STORY_TABLE_MAX_PX = 480

# The narrowest an auto column is squeezed to, or a share column given, in pixels.
_TABLE_MIN_COLUMN_PX = 48
_TABLE_COLUMN_PADDING_PX = 12


def fit_auto_widths(natural: Sequence[int], available: int) -> list[int]:
    """Auto columns' widths: their natural widths when they fit in ``available``,
    otherwise the widest are cut to one common width, so the narrow columns
    keep their content on one line and only the widest wrap. Typst sizes its
    auto columns the same way, so a table reads alike on screen and on paper.
    """

    if sum(natural) <= available:
        return list(natural)
    # Find the cap: the widest columns are cut to it, the rest stay as they are.
    remaining, untouched = available, sorted(natural)
    while untouched:
        cap = remaining // len(untouched)
        if untouched[0] > cap:
            break
        remaining -= untouched.pop(0)
    else:
        return list(natural)
    cap = max(_TABLE_MIN_COLUMN_PX, remaining // len(untouched))
    return [min(width, cap) for width in natural]


class _TableColumnSizer(QObject):
    """Sizes a table's columns to the width it is shown at, and again whenever that changes.

    Fixed (mm) columns are set first; auto columns fit their content, the
    widest wrapping only if the table would not fit otherwise; share columns
    split whatever is left. Rows are then made tall enough for what wrapped.
    """

    def __init__(self, table: QTableWidget, widths: Sequence[tuple[str, float | None]], zoom: float) -> None:
        super().__init__(table)
        self.table = table
        self.widths = list(widths)
        self.zoom = zoom
        # Measured once: the widths the columns' content and headers ask for,
        # with a little room either side so text does not touch the grid.
        table.resizeColumnsToContents()
        self.natural = [table.columnWidth(index) + _TABLE_COLUMN_PADDING_PX for index in range(table.columnCount())]
        # The viewport is what the columns fill; the table is watched as well,
        # since a layout can resize it without the viewport hearing of it.
        table.viewport().installEventFilter(self)
        table.installEventFilter(self)
        self.apply()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.apply()
        return False

    def column_widths(self, available: int) -> list[int]:
        px_per_mm = self.table.logicalDpiX() / 25.4 * self.zoom
        widths = [0] * len(self.widths)
        autos = [index for index, (kind, _) in enumerate(self.widths) if kind == "auto"]
        shares = {index: value for index, (kind, value) in enumerate(self.widths) if kind == "share"}

        for index, (kind, value) in enumerate(self.widths):
            if kind == "mm":
                widths[index] = round(value * px_per_mm)
        fixed = sum(widths)

        fitted = fit_auto_widths(
            [self.natural[index] for index in autos],
            max(0, available - fixed - _TABLE_MIN_COLUMN_PX * len(shares)),
        )
        for index, width in zip(autos, fitted):
            widths[index] = width

        leftover = max(0, available - sum(widths))
        total_share = sum(shares.values())
        for index, share in shares.items():
            widths[index] = max(_TABLE_MIN_COLUMN_PX, int(leftover * share / total_share))
        return widths

    def apply(self) -> None:
        available = self.table.viewport().width()
        if available <= 0:
            return
        for index, width in enumerate(self.column_widths(available)):
            self.table.setColumnWidth(index, width)
        self.table.resizeRowsToContents()
        self._fit_header_height()
        self._fit_to_content()
        # Sizing can show or hide a scroll bar, which moves the viewport's edge
        # without always telling us; size once more if it moved.
        if self.table.viewport().width() != available:
            QTimer.singleShot(0, self.apply)

    def _fit_header_height(self) -> None:
        """Make the header row tall enough for its tallest header, wrapped to its column."""

        table = self.table
        header = table.horizontalHeader()
        padding = 8
        heights = []
        for index in range(table.columnCount()):
            item = table.horizontalHeaderItem(index)
            if item is None:
                continue
            bounds = QFontMetrics(item.font()).boundingRect(
                QRect(0, 0, max(1, table.columnWidth(index) - padding), 10_000),
                int(Qt.AlignCenter | Qt.TextWordWrap),
                item.text(),
            )
            heights.append(bounds.height() + padding)
        if heights:
            header.setFixedHeight(max(heights))

    def content_size(self) -> tuple[int, int | None]:
        """How big the table needs to be to show everything without scrolling:
        its rows' height, and its columns' natural width - or None for the
        width when a share column is to take whatever width there is."""

        table = self.table
        frame = 2 * table.frameWidth()
        vertical_header = table.verticalHeader().width() if table.verticalHeader().isVisible() else 0
        height = frame + table.horizontalHeader().height()
        height += sum(table.rowHeight(row) for row in range(table.rowCount()))
        if table.horizontalScrollBar().isVisible():
            height += table.horizontalScrollBar().height()
        if any(kind == "share" for kind, _ in self.widths):
            return None, height
        width = frame + vertical_header + sum(self.natural)
        if table.verticalScrollBar().isVisible():
            width += table.verticalScrollBar().width()
        return width, height

    def _fit_to_content(self) -> None:
        # Never bigger than what it shows: a short or narrow table is not left
        # in a box of empty white. It still shrinks, and scrolls, to fit less.
        width, height = self.content_size()
        self.table.setMaximumHeight(height)
        self.table.setMaximumWidth(_QWIDGETSIZE_MAX if width is None else width)


# A table's colours: those of the page, as the PDF sets it, never the desktop theme's.
_TABLE_COLOURS = {
    QPalette.ColorRole.Base: "#ffffff",
    QPalette.ColorRole.AlternateBase: "#f8f9fa",
    QPalette.ColorRole.Window: "#ffffff",
    QPalette.ColorRole.Text: "#202124",
    QPalette.ColorRole.WindowText: "#202124",
    # The header row, as the PDF fills it.
    QPalette.ColorRole.Button: "#f3f4f6",
    QPalette.ColorRole.ButtonText: "#202124",
    QPalette.ColorRole.Highlight: "#cfe3fc",
    QPalette.ColorRole.HighlightedText: "#202124",
}


def _table_palette(base: QPalette) -> QPalette:
    palette = QPalette(base)
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
        for role, colour in _TABLE_COLOURS.items():
            palette.setColor(group, role, QColor(colour))
    return palette


def populate_table_widget(
    table: QTableWidget,
    preview: TablePreview,
    table_view_spec: pfig.Table | None = None,
    *,
    runtime: LimelightRuntime | None = None,
    zoom: float = 1.0,
) -> None:
    """Fill a table widget; with a ``runtime`` its type is the document's table typography."""

    table.clear()
    table.setRowCount(len(preview.rows))
    table.setColumnCount(len(preview.columns))
    table.setHorizontalHeaderLabels(preview.headers or preview.columns)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)

    header_base = cell_base = None
    if runtime is not None:
        header_base = qfont_for(runtime.typography.table_header, runtime.fonts, zoom)
        cell_base = qfont_for(runtime.typography.table_cell, runtime.fonts, zoom)
        table.setFont(cell_base)
        table.horizontalHeader().setFont(header_base)
        table.verticalHeader().setFont(cell_base)

    header_styles = table_view_header_styles(table_view_spec)
    if header_styles or header_base is not None:
        header_font = _qt_font(header_styles, header_base)
        for column_index in range(len(preview.columns)):
            header_item = table.horizontalHeaderItem(column_index)
            if header_item is not None:
                header_item.setFont(header_font)

    # A table in the document reads as one: its cells start at the top of
    # their row, by the text they go with, and it has no row numbers. A
    # dataset's raw data keeps both, as a data grid does.
    is_document_table = table_view_spec is not None
    table.verticalHeader().setVisible(not is_document_table)
    # A table is page content, set like the PDF's: dark text on white, under a
    # light grey header, whatever the desktop's theme. Only the app around it
    # follows a dark theme.
    table.setPalette(_table_palette(table.palette()))
    # A header narrowed to fit wraps onto a second line, as in the PDF,
    # rather than losing its ends.
    table.horizontalHeader().setDefaultAlignment(Qt.AlignCenter | Qt.TextWordWrap)
    vertical = Qt.AlignTop if is_document_table else Qt.AlignVCenter

    for row_index, row in enumerate(preview.rows):
        for column_index, value in enumerate(row):
            item = QTableWidgetItem(value)
            alignment = table_view_column_alignment(table_view_spec, preview, column_index)
            item.setTextAlignment((_QT_ALIGNMENT[alignment] & ~Qt.AlignVertical_Mask) | vertical)
            cell_styles = table_view_cell_styles(table_view_spec, row_index, column_index)
            if cell_styles or cell_base is not None:
                item.setFont(_qt_font(cell_styles, cell_base))
            table.setItem(row_index, column_index, item)

    # Filled again at a new zoom: the old sizer is replaced, not stacked.
    previous = getattr(table, "_ll_column_sizer", None)
    if previous is not None:
        table.viewport().removeEventFilter(previous)
        table.removeEventFilter(previous)
        previous.deleteLater()
    widths = [table_view_column_width(table_view_spec, column) for column in preview.columns]
    table._ll_column_sizer = _TableColumnSizer(table, widths, zoom)


def is_table_view_figure(figure_model: pfig.Figure) -> bool:
    return figure_model.table is not None


class TableViewWindow(QMainWindow):
    def __init__(
        self,
        runtime: LimelightRuntime,
        dataset_id: str,
        column: str | None,
        *,
        on_closed: Callable[[str, str | None], None],
    ) -> None:
        super().__init__()
        self.runtime = runtime
        self.dataset_id = dataset_id
        self.column = column
        self._on_closed = on_closed
        self.setWindowIcon(application_icon())

        preview = runtime.table_preview(dataset_id, column, limit=2000)
        self.setWindowTitle(f"{preview.title} - Limelight")

        content = QWidget()
        layout = QVBoxLayout(content)

        heading = QLabel(preview.title)
        heading.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(heading)

        if preview.truncated:
            status = QLabel(f"Showing {len(preview.rows):,} of {preview.total_rows:,} rows")
            layout.addWidget(status)
        if preview.unavailable:
            layout.addWidget(QLabel(preview.unavailable))

        table = QTableWidget()
        populate_table_widget(table, preview)
        layout.addWidget(table, stretch=1)

        save_button = QPushButton("Save to CSV")
        save_button.clicked.connect(self._on_save_csv)
        layout.addWidget(save_button)

        self.setCentralWidget(content)

    def _on_save_csv(self) -> None:
        default_name = self.column or self.dataset_id
        path, _ = QFileDialog.getSaveFileName(self, "Save to CSV", f"{default_name}.csv", "CSV Files (*.csv)")
        if not path:
            return
        estimated_bytes = self.runtime.estimate_table_csv_size_bytes(self.dataset_id, self.column)
        if estimated_bytes > 100 * 1024 * 1024:
            estimated_mb = estimated_bytes / (1024 * 1024)
            answer = QMessageBox.question(
                self,
                "Save to CSV",
                f"This export is approximately {estimated_mb:.0f} MB. Continue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        try:
            self.runtime.export_table_csv(self.dataset_id, self.column, path)
        except (OSError, LimelightError, ValueError, ss.Error) as error:
            logger.exception("Save to CSV failed for %s", path)
            QMessageBox.critical(self, "Save to CSV", str(error))
            return
        self.statusBar().showMessage(f"Saved to {path}", 4000)

    def closeEvent(self, event: Any) -> None:
        self._on_closed(self.dataset_id, self.column)
        super().closeEvent(event)
