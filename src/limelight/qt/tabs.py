"""The main window's tabs (Story, Figures, Tables, Data, Parameters) and the windows they pop out."""

from __future__ import annotations

import logging
from typing import Any, Sequence

import pfig
import seriessource as ss
from pfig.mpl.source import to_float as _to_float
from PySide6.QtCore import (
    QSignalBlocker,
    Qt,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..errors import LimelightError
from ..runtime import (
    figure_label,
)
from .figures import FigureViewWindow, InteractiveFigureViewPanel
from .story import StoryBlockPanel
from .tables import TableViewWindow, is_table_view_figure, populate_table_widget

logger = logging.getLogger(__name__)


# The figure view a Figures-tab row stands for, where the row is a view rather
# than the spec above it.
FIGURE_VIEW_ID_ROLE = Qt.UserRole + 1


class WindowTabs:
    """The window's tabs, mixed into `LimelightWindow`: building them for a
    runtime, what each tree shows and does when chosen, and the figure and
    table windows they pop out. Every method works on the window's own
    state (`runtime`, the trees and panels it holds)."""

    def _build_central_tabs(self) -> None:
        if self.story_blocks is not None:
            self.story_blocks.dispose()
            self.story_blocks = None

        # Every widget below belongs to the document being replaced. The story
        # tab is built first and asks the figures tab what is selected, so a
        # reference left here is a question about the old document answered
        # against the new runtime - which is how opening a second package used
        # to fail before it had drawn anything.
        self.story_tree = None
        self.figure_view_tree = None
        self.figure_view_title = None
        self.figure_view_caption = None
        self.figure_view_panel = None
        self.table_tree = None
        self.table_title = None
        self.table_widget = None
        self.table_caption = None
        self._shown_table_id = None

        runtime = self.runtime
        runtime.cache_progress = self._report_cache_progress
        tabs = QTabWidget()
        # Every tab is built, so the wiring between them holds, but a tab with
        # nothing to show is hidden rather than left empty: a package with no
        # parameters has no Parameters tab. Tabs are found by name, never by
        # index, so hiding one moves nothing.
        for widget, title, has_content in (
            (self._build_story_tab(), "Story", bool(runtime.story_blocks)),
            (self._build_figures_tab(), "Figures", bool(self._plot_figure_ids())),
            (self._build_tables_tab(), "Tables", bool(self._table_figure_ids())),
            (self._build_data_tab(), "Data", bool(runtime.datasets)),
            (self._build_control_parameters_tab(), "Parameters", bool(runtime.control_parameters)),
        ):
            index = tabs.addTab(widget, title)
            tabs.setTabVisible(index, has_content)
        self.tabs = tabs
        self.setCentralWidget(tabs)
    def _close_figure_view_windows(self) -> None:
        for window in list(self.figure_view_windows.values()):
            window.close()
        self.figure_view_windows.clear()

    def _close_table_view_windows(self) -> None:
        for window in list(self.table_view_windows.values()):
            window.close()
        self.table_view_windows.clear()

    def _build_story_tab(self) -> QWidget:
        splitter = QSplitter(Qt.Horizontal)

        self.story_tree = QTreeWidget()
        self.story_tree.setHeaderHidden(True)
        self.story_tree.itemSelectionChanged.connect(self._on_story_selected)
        splitter.addWidget(self.story_tree)

        content = QWidget()
        layout = QVBoxLayout(content)
        self.story_blocks = StoryBlockPanel(
            self.runtime,
            on_parameter_changed=self._on_parameter_changed,
            on_popout_requested=self._popout_story_figure,
        )
        # The wheel and the keyboard zoom the story directly, so the menu hears
        # about it from the story rather than from whatever asked for it.
        self.story_blocks.zoomChanged.connect(lambda _: self._sync_view_menu())
        self.story_blocks.renderProgress.connect(self._render_progress.report)
        layout.addWidget(self.story_blocks, stretch=1)
        splitter.addWidget(content)
        splitter.setStretchFactor(1, 1)

        self._populate_story_tree()
        return splitter

    def _build_figures_tab(self) -> QWidget:
        splitter = QSplitter(Qt.Horizontal)

        self.figure_view_tree = QTreeWidget()
        self.figure_view_tree.setHeaderLabels(["Figures"])
        self.figure_view_tree.setRootIsDecorated(True)
        self.figure_view_tree.itemSelectionChanged.connect(self._on_figure_selected)
        self.figure_view_tree.itemDoubleClicked.connect(self._on_figure_double_clicked)
        splitter.addWidget(self.figure_view_tree)

        content = QWidget()
        layout = QVBoxLayout(content)
        self.figure_view_title = QLabel()
        self.figure_view_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(self.figure_view_title)

        self.figure_view_panel = InteractiveFigureViewPanel(self.runtime, on_parameter_changed=self._on_parameter_changed)
        layout.addWidget(self.figure_view_panel, stretch=1)

        self.figure_view_caption = QLabel()
        self.figure_view_caption.setWordWrap(True)
        layout.addWidget(self.figure_view_caption)
        splitter.addWidget(content)
        splitter.setStretchFactor(1, 1)

        self._populate_figure_view_tree()
        return splitter

    def _plot_figure_ids(self) -> list[str]:
        return [spec_id for spec_id in self.runtime.figure_order if not is_table_view_figure(self.runtime.figures[spec_id].figure)]

    def _table_figure_ids(self) -> list[str]:
        return [spec_id for spec_id in self.runtime.figure_order if is_table_view_figure(self.runtime.figures[spec_id].figure)]

    def _build_tables_tab(self) -> QWidget:
        """Every table in the package, listed on the left and shown in full on the right."""

        splitter = QSplitter(Qt.Horizontal)

        self.table_tree = QTreeWidget()
        self.table_tree.setHeaderLabels(["Tables"])
        self.table_tree.setRootIsDecorated(False)
        self.table_tree.itemSelectionChanged.connect(self._on_table_selected)
        # Double-clicking pops the table out into a window of its own, as for a figure.
        self.table_tree.itemDoubleClicked.connect(self._on_figure_double_clicked)
        splitter.addWidget(self.table_tree)

        content = QWidget()
        layout = QVBoxLayout(content)
        self.table_title = QLabel()
        self.table_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(self.table_title)

        self.table_widget = QTableWidget()
        self.table_widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table_widget, stretch=1)

        self.table_caption = QLabel()
        self.table_caption.setWordWrap(True)
        layout.addWidget(self.table_caption)
        # What a short table leaves goes below its caption, not into the table.
        layout.addStretch(0)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        save_button = QPushButton("Save to CSV")
        save_button.setToolTip("Save the table's data, every row and column, as a CSV file")
        save_button.clicked.connect(self._on_save_table_csv)
        buttons.addWidget(save_button)
        layout.addLayout(buttons)

        splitter.addWidget(content)
        splitter.setStretchFactor(1, 1)

        self._populate_table_tree()
        return splitter

    def _populate_table_tree(self) -> None:
        if self.table_tree is None:
            return
        first: QTreeWidgetItem | None = None
        for spec_id in self._table_figure_ids():
            # A table is listed under the number the story shows it at, if it shows it.
            numbers = [self.runtime.figure_view_number(view_id) for view_id in self.runtime.figure_views_of(spec_id)]
            number = next((n for n in numbers if n is not None), None)
            item = QTreeWidgetItem([self.runtime.figure_view_heading(spec_id, number=number)])
            item.setData(0, Qt.UserRole, spec_id)
            self.table_tree.addTopLevelItem(item)
            first = first or item
        self.table_tree.resizeColumnToContents(0)
        if first is not None:
            blocker = QSignalBlocker(self.table_tree)
            self.table_tree.setCurrentItem(first)
            del blocker
            self._show_table(first.data(0, Qt.UserRole), heading=first.text(0))

    def _on_table_selected(self) -> None:
        if self.table_tree is None:
            return
        items = self.table_tree.selectedItems()
        if items:
            self._show_table(items[0].data(0, Qt.UserRole), heading=items[0].text(0))

    def _show_table(self, spec_id: str, *, heading: str) -> None:
        if self.table_widget is None or self.table_title is None or self.table_caption is None:
            return
        figure_model = self.runtime.figures[spec_id].figure
        table_view_spec = figure_model.table
        preview = self.runtime.table_view_preview(table_view_spec)
        self.table_title.setText(heading)
        caption = figure_model.caption or ""
        if preview.truncated:
            caption = f"{caption}\n\nShowing {len(preview.rows):,} of {preview.total_rows:,} rows.".strip()
        if preview.unavailable:
            caption = f"{caption}\n\n{preview.unavailable}.".strip()
        self.table_caption.setText(caption)
        populate_table_widget(self.table_widget, preview, table_view_spec, runtime=self.runtime)
        self._shown_table_id = spec_id

    def _on_save_table_csv(self) -> None:
        if self._shown_table_id is None:
            return
        dataset_id = self.runtime.figures[self._shown_table_id].figure.table.data
        path, _ = QFileDialog.getSaveFileName(self, "Save to CSV", f"{dataset_id}.csv", "CSV Files (*.csv)")
        if not path:
            return
        try:
            self.runtime.export_table_csv(dataset_id, None, path)
        except (OSError, LimelightError, ValueError, ss.Error) as error:
            logger.exception("Save to CSV failed for %s", path)
            QMessageBox.critical(self, "Save to CSV", str(error))
            return
        self.statusBar().showMessage(f"Saved to {path}", 4000)

    def _build_data_tab(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)

        tree = QTreeWidget()
        tree.setHeaderLabels(["Name", "Kind", "Path/Unit", "Rows"])
        tree.itemDoubleClicked.connect(self._on_data_double_clicked)
        layout.addWidget(tree)

        for dataset_id, spec in self.runtime.datasets.items():
            files = [*spec.files(), *(url.url for url in spec.urls())]
            dataset_item = QTreeWidgetItem([spec.title or dataset_id, "dataset", ", ".join(files), ""])
            dataset_item.setData(0, Qt.UserRole, ("table", dataset_id))
            tree.addTopLevelItem(dataset_item)
            for table in spec.tables:
                rows = table.row_count
                for column in table.columns:
                    array_item = QTreeWidgetItem(
                        [column.label or column.name, column.dtype, column.unit or "", f"{rows:,}"]
                    )
                    array_item.setData(0, Qt.UserRole, ("array", dataset_id, column.name))
                    dataset_item.addChild(array_item)
            dataset_item.setExpanded(True)

        tree.resizeColumnToContents(0)
        return panel

    def _build_control_parameters_tab(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        form = QFormLayout()
        layout.addLayout(form)
        layout.addStretch(1)

        for parameter_id, parameter in self.runtime.control_parameters.items():
            kind = parameter.KIND
            current_value = self.runtime.control_parameter_value(parameter_id)
            label_text = parameter.label or parameter_id

            if kind == "discrete":
                combo = QComboBox()
                for option in parameter.options:
                    combo.addItem(option.label or option.value, option.value)
                current_index = combo.findData(current_value)
                if current_index >= 0:
                    blocker = QSignalBlocker(combo)
                    combo.setCurrentIndex(current_index)
                    del blocker
                combo.currentIndexChanged.connect(
                    lambda index, control_combo=combo, selected_parameter=parameter_id: (
                        self._control_parameter_widget_changed(selected_parameter, control_combo.itemData(index))
                    )
                )
                form.addRow(label_text, combo)
                continue

            if kind == "integer":
                minimum, maximum = parameter.min, parameter.max
                spin_box = QSpinBox()
                spin_box.setRange(minimum, maximum)
                blocker = QSignalBlocker(spin_box)
                spin_box.setValue(int(current_value))
                del blocker
                spin_box.valueChanged.connect(
                    lambda value, selected_parameter=parameter_id: (
                        self._control_parameter_widget_changed(selected_parameter, value)
                    )
                )
                form.addRow(label_text, spin_box)
                continue

            if kind == "float":
                minimum, maximum = parameter.min, parameter.max
                double_spin_box = QDoubleSpinBox()
                double_spin_box.setDecimals(6)
                double_spin_box.setRange(minimum, maximum)
                blocker = QSignalBlocker(double_spin_box)
                double_spin_box.setValue(_to_float(current_value) or 0.0)
                del blocker
                double_spin_box.valueChanged.connect(
                    lambda value, selected_parameter=parameter_id: (
                        self._control_parameter_widget_changed(selected_parameter, value)
                    )
                )
                form.addRow(label_text, double_spin_box)
                continue

        return panel

    def _control_parameter_widget_changed(self, parameter_id: str, value: Any) -> None:
        if value is None:
            return
        try:
            changed = self.runtime.set_control_parameter_value(parameter_id, value)
        except (KeyError, ValueError, TypeError) as error:
            logger.exception("Invalid control parameter value for %s", parameter_id)
            QMessageBox.warning(self, "Invalid Control Value", str(error))
            return
        if not changed:
            return
        logger.info("Parameter %s set to %s", parameter_id, value)
        self._on_parameter_changed()

    def _on_data_double_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        entry = item.data(0, Qt.UserRole)
        if not entry:
            return
        if entry[0] == "table":
            self._open_or_focus_table(entry[1], None)
        elif entry[0] == "array":
            self._open_or_focus_table(entry[1], entry[2])

    def _populate_story_tree(self) -> None:
        if self.story_tree is None:
            return

        story_tree = self.story_tree
        story_tree.clear()
        items: dict[str, QTreeWidgetItem] = {}
        stack: list[tuple[int, QTreeWidgetItem]] = []

        for section in self.runtime.story_sections:
            item = QTreeWidgetItem([section.title])
            item.setData(0, Qt.UserRole, section.id)
            items[section.id] = item
            while stack and stack[-1][0] >= section.level:
                stack.pop()
            if stack:
                stack[-1][1].addChild(item)
            else:
                story_tree.addTopLevelItem(item)
            stack.append((section.level, item))
            item.setExpanded(True)

        if self.runtime.story_sections:
            first_section = self.runtime.story_sections[0]
            blocker = QSignalBlocker(story_tree)
            story_tree.setCurrentItem(items[first_section.id])
            del blocker
        self._show_story_document()

    def _populate_figure_view_tree(self) -> None:
        """List the figure specs, each expanding to the views that render it.

        A spec is the reusable definition and carries no number; the views
        under it carry the numbers a reader sees, from the one story sequence
        that also numbers the images. Showing the relationship is the point:
        one plot appearing three times in a story is three numbered figures.
        """

        if self.figure_view_tree is None:
            return

        figure_view_tree = self.figure_view_tree
        # Tables have a tab of their own.
        self._figure_order = self._plot_figure_ids()
        first_selectable: QTreeWidgetItem | None = None

        for figure_id in self._figure_order:
            spec_item = QTreeWidgetItem([self.runtime.figure_view_heading(figure_id)])
            spec_item.setData(0, Qt.UserRole, figure_id)
            figure_view_tree.addTopLevelItem(spec_item)
            if first_selectable is None:
                first_selectable = spec_item

            for figure_view_id in self.runtime.figure_views_of(figure_id):
                number = self.runtime.figure_view_number(figure_view_id)
                # An unnumbered view is one the story never shows, so its id is
                # the only thing that tells it from its siblings.
                word = figure_label(self.runtime.figures[figure_id].figure)
                label = f"{word} {number}" if number is not None else figure_view_id
                view_item = QTreeWidgetItem([label])
                view_item.setData(0, Qt.UserRole, figure_id)
                view_item.setData(0, FIGURE_VIEW_ID_ROLE, figure_view_id)
                spec_item.addChild(view_item)

        figure_view_tree.expandAll()
        figure_view_tree.resizeColumnToContents(0)

        # Open on a numbered view where there is one, so the first thing shown
        # is a figure as the story presents it.
        if first_selectable is not None:
            if first_selectable.childCount() > 0:
                first_selectable = first_selectable.child(0)
            blocker = QSignalBlocker(figure_view_tree)
            figure_view_tree.setCurrentItem(first_selectable)
            del blocker
            self._show_selected_figure(first_selectable)

    def _on_story_selected(self) -> None:
        if self.story_tree is None:
            return
        items = self.story_tree.selectedItems()
        if items:
            section_id = items[0].data(0, Qt.UserRole)
            if section_id and self.story_blocks is not None:
                self.story_blocks.scroll_to_section(section_id)

    def _figure_target(
        self, item: QTreeWidgetItem
    ) -> tuple[str | None, int | None, tuple[dict[str, Any], ...]]:
        """What a tree row stands for: a bare spec, or one view of it."""

        figure_id = item.data(0, Qt.UserRole)
        figure_view_id = item.data(0, FIGURE_VIEW_ID_ROLE)
        if not figure_id or figure_view_id is None:
            return figure_id, None, ()

        if figure_view_id not in self.runtime.views:
            return figure_id, None, ()
        return (
            figure_id,
            self.runtime.figure_view_number(figure_view_id),
            self.runtime.views[figure_view_id][1].actions,
        )

    def _show_selected_figure(self, item: QTreeWidgetItem) -> None:
        figure_id, figure_number, figure_view_actions = self._figure_target(item)
        if figure_id:
            self._show_figure(
                figure_id,
                figure_number=figure_number,
                figure_view_actions=figure_view_actions,
            )

    def _on_figure_selected(self) -> None:
        if self.figure_view_tree is None:
            return
        items = self.figure_view_tree.selectedItems()
        if not items:
            return
        self._show_selected_figure(items[0])

    def _on_figure_double_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        figure_id, figure_number, figure_view_actions = self._figure_target(item)
        if figure_id:
            self._open_or_focus_figure(
                figure_id,
                figure_number=figure_number,
                figure_view_actions=figure_view_actions,
            )

    def _popout_story_figure(
        self,
        figure_id: str,
        figure_number: int | None,
        figure_view_actions: Sequence[pfig.Action],
    ) -> None:
        self._open_or_focus_figure(
            figure_id,
            figure_number=figure_number,
            figure_view_actions=figure_view_actions,
        )

    def _show_story_document(self) -> None:
        if self.story_blocks is None:
            return

        start_time = self.runtime.timing.start()
        self._begin_wait_state("Rendering story...")
        try:
            blocks = self.runtime.story_blocks
            self.story_blocks.show_blocks(blocks, self.runtime.story_sections)
            self._apply_story_state_to_figures_tab()
        finally:
            self._end_wait_state()
            self.runtime.timing.log(
                "story.document.render",
                start_time,
                [
                    ("path", self.runtime.story_path),
                    ("blocks", len(blocks)),
                ],
            )

    def _show_figure(
        self,
        figure_id: str,
        *,
        figure_number: int | None = None,
        figure_view_actions: Sequence[pfig.Action] = (),
    ) -> None:
        if self.figure_view_title is None or self.figure_view_caption is None or self.figure_view_panel is None:
            return

        figure_model = self.runtime.figures[figure_id].figure
        self.figure_view_title.setText(
            self.runtime.figure_view_heading(figure_id, number=figure_number)
        )
        self.figure_view_caption.setText(figure_model.caption or "")
        self.figure_view_panel.show_figure(
            figure_id,
            figure_number=figure_number,
            figure_view_actions=figure_view_actions,
        )

    def _open_or_focus_figure(
        self,
        figure_id: str,
        *,
        figure_number: int | None = None,
        figure_view_actions: Sequence[pfig.Action] | None = None,
    ) -> None:
        resolved_index = figure_number
        figure_actions = tuple(
            () if figure_view_actions is None else figure_view_actions
        )
        window_key = (figure_id, resolved_index)
        window = self.figure_view_windows.get(window_key)
        if window is None:
            window = FigureViewWindow(
                self.runtime,
                figure_id,
                figure_number=resolved_index,
                figure_view_actions=figure_actions,
                on_closed=lambda closed_id, closed_index: self.figure_view_windows.pop((closed_id, closed_index), None),
                on_parameter_changed=self._on_parameter_changed,
            )
            window.resize(900, 650)
            self.figure_view_windows[window_key] = window

        window.show()
        window.apply_story_state(
            figure_number=resolved_index,
            figure_view_actions=figure_actions,
        )
        window.raise_()
        window.activateWindow()

    def _open_or_focus_table(self, dataset_id: str, column: str | None) -> None:
        window_key = (dataset_id, column)
        window = self.table_view_windows.get(window_key)
        if window is None:
            window = TableViewWindow(
                self.runtime,
                dataset_id,
                column,
                on_closed=lambda closed_id, closed_column: self.table_view_windows.pop(
                    (closed_id, closed_column), None
                ),
            )
            window.resize(700, 500)
            self.table_view_windows[window_key] = window

        window.show()
        window.raise_()
        window.activateWindow()

    def _redraw_open_figure_view_windows(self) -> None:
        for window in list(self.figure_view_windows.values()):
            window.redraw()

    def _on_parameter_changed(self) -> None:
        if self.story_blocks is not None:
            self.story_blocks.redraw_figures()
        if self.figure_view_panel is not None:
            self.figure_view_panel.redraw()
        self._redraw_open_figure_view_windows()
        # A figure toolbar may have toggled debug mode; the menu follows the flag.
        self._sync_view_menu()

    def _apply_story_state_to_figures_tab(self) -> None:
        if self.figure_view_tree is None or self.figure_view_panel is None:
            return

        items = self.figure_view_tree.selectedItems()
        if not items:
            return

        self._show_selected_figure(items[0])

