"""The main window: its menus, opening and reloading, the view settings, PDF export and issue reports."""

from __future__ import annotations

import base64
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import seriessource as ss
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEventLoop,
    QIODevice,
    Qt,
    QThreadPool,
    QTimer,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QTableWidget,
    QTabWidget,
    QToolBar,
    QToolButton,
    QTreeWidget,
)

from .. import updates
from ..errors import LimelightError
from ..geometry import DEFAULT_PAGE_HEIGHT_MM, DEFAULT_PAGE_WIDTH_MM, PageGeometry
from ..logging_config import log_file_path
from ..manifest import Manifest
from ..pdf_export import (
    FigurePdfOptions,
    PdfExportError,
    default_pdf_path,
    write_story_pdf,
)
from ..reader import LimelightPackage, open_limelight
from ..runtime import LimelightRuntime
from ..settings import load_settings
from .common import application_icon, register_document_fonts
from .document_info import show_document_information
from .downloads import RemoteDataBar, SettingsDialog, fetch_remote_files
from .figures import FigureViewWindow, InteractiveFigureViewPanel
from .packages import PACKAGE_FILE_FILTER, add_recent_package, load_recent_packages
from .progress import CacheProgressIndicator, CacheProgressSignals, RenderProgressIndicator
from .story import StoryBlockPanel
from .tables import TableViewWindow
from .tabs import WindowTabs
from .update_dialog import UpdateCheckTask, UpdateDialog

logger = logging.getLogger(__name__)


A4_WIDTH_MM = DEFAULT_PAGE_WIDTH_MM
A4_HEIGHT_MM = DEFAULT_PAGE_HEIGHT_MM


def _pixmap_png_base64(pixmap: Any) -> str:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    try:
        if not pixmap.save(buffer, "PNG"):
            raise OSError("Could not encode screenshot as PNG")
    finally:
        buffer.close()
    return base64.b64encode(bytes(data)).decode("ascii")


def _shortcuts(standard: QKeySequence.StandardKey, *extras: str) -> list[QKeySequence]:
    """The platform's bindings for ``standard``, plus any of ``extras`` it lacks.

    A key sequence registered twice on one action - which is what happens
    when a platform's standard binding is also listed by hand - is an
    ambiguous shortcut to Qt, and an ambiguous shortcut triggers nothing.
    """

    shortcuts = list(QKeySequence.keyBindings(standard))
    for extra in extras:
        sequence = QKeySequence(extra)
        if sequence not in shortcuts:
            shortcuts.append(sequence)
    return shortcuts


class LimelightWindow(WindowTabs, QMainWindow):
    def __init__(
        self,
        package: LimelightPackage,
        manifest: Manifest,
        *,
        debug_timing: bool = False,
        dbg_server_port: int | None = None,
    ) -> None:
        super().__init__()
        # The app reads with downloads off: a url file is fetched only once the
        # reader agrees (qt.downloads), and a series not downloaded is blanked.
        ss.downloads.mode("never")
        self.debug_timing = debug_timing
        self.runtime = LimelightRuntime(package, manifest, debug_timing=debug_timing)
        self._dbg_server: Any = None
        self._dbg_server_port = dbg_server_port
        register_document_fonts(self.runtime)
        # Remote data is fetched once the window is shown (showEvent), never
        # before: the reader sees the window, and the bar says where the data
        # comes from, before anything leaves the machine (RSI §4.3, RV-1).
        self._shown_once = False
        self._fetching_remote_data = False
        self.setWindowIcon(application_icon())
        # Pop-out figure windows, by (figure id, view id): a view's own, or the figure as written's (None).
        self.figure_view_windows: dict[tuple[str, str | None], FigureViewWindow] = {}
        self.table_view_windows: dict[tuple[str, str | None], "TableViewWindow"] = {}
        self._recent_paths: list[str] = load_recent_packages()
        self._busy_cursor_active = False
        self.tabs: QTabWidget | None = None
        self.story_tree: QTreeWidget | None = None
        self.story_blocks: StoryBlockPanel | None = None
        self.figure_view_tree: QTreeWidget | None = None
        self.figure_view_title: QLabel | None = None
        self.figure_view_panel: InteractiveFigureViewPanel | None = None
        self.figure_view_caption: QLabel | None = None
        self.table_tree: QTreeWidget | None = None
        self.table_title: QLabel | None = None
        self.table_widget: QTableWidget | None = None
        self.table_caption: QLabel | None = None
        self._shown_table_id: str | None = None
        self._cache_progress = CacheProgressIndicator()
        self.statusBar().addPermanentWidget(self._cache_progress)
        self._render_progress = RenderProgressIndicator()
        self.statusBar().addPermanentWidget(self._render_progress)
        self._cache_progress_signals = CacheProgressSignals()
        self._cache_progress_signals.progress.connect(self._on_cache_progress)
        self._update_window_title()
        self._build_menus()
        self._add_recent_path(package.path)

        self.remote_bar = RemoteDataBar(self)
        self.remote_bar.sign_out_requested.connect(self._sign_out_of)
        self._remote_bar_toolbar = QToolBar("Data from the internet", self)
        self._remote_bar_toolbar.setObjectName("remote-data-toolbar")
        self._remote_bar_toolbar.setMovable(False)
        self._remote_bar_toolbar.setFloatable(False)
        self._remote_bar_toolbar.toggleViewAction().setVisible(False)
        self._remote_bar_toolbar.addWidget(self.remote_bar)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._remote_bar_toolbar)
        self._remote_bar_toolbar.setVisible(bool(self.runtime.urls()))

        self._build_central_tabs()

        if self._dbg_server_port is not None:
            self._start_dbg_server(self._dbg_server_port)

    def _start_dbg_server(self, port: int) -> None:
        from .. import dbg_server

        self._dbg_server = dbg_server.DebugServer(
            port=port,
            on_reload=self._reload_package,
            on_scroll_to=self._dbg_scroll_to,
            on_open_figure=self._dbg_open_figure,
        )
        self._dbg_server.start()

    def _dbg_scroll_to(self, target: str) -> bool:
        if self.story_blocks is None:
            return False
        if target in self.story_blocks._anchor_widgets:
            self.story_blocks.scroll_to_anchor(target)
            return True
        if target in self.story_blocks._section_widgets:
            self.story_blocks.scroll_to_section(target)
            return True
        return False

    def _dbg_open_figure(self, figure_id: str) -> bool:
        if figure_id not in self.runtime.figures:
            return False
        self._open_or_focus_figure(figure_id)
        return True

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        if not self._shown_once:
            self._shown_once = True
            QTimer.singleShot(0, self, self._fetch_remote_data)

    def _fetch_remote_data(self) -> None:
        """Fetch the open package's remote files (asking first), then redraw if any arrived."""
        has_remote = bool(self.runtime.urls())
        self._remote_bar_toolbar.setVisible(has_remote)
        if not has_remote or self._fetching_remote_data:
            return
        self._fetching_remote_data = True
        runtime = self.runtime
        try:
            downloaded = fetch_remote_files(self, runtime, bar=self.remote_bar)
        finally:
            self._fetching_remote_data = False
        if downloaded and self.runtime is runtime:
            self._build_central_tabs()

    def _sign_out_of(self, resource: str) -> None:
        from seriessource import signin

        from .downloads import run_off_gui_thread, summarize

        store = signin.store()
        try:
            run_off_gui_thread(lambda: store.sign_out(resource))
        except ss.SignInError as error:
            QMessageBox.warning(self, "Sign Out", str(error))
        self.remote_bar.show_summary(summarize(self.runtime, store))

    def _report_cache_progress(self, dataset_id: str, column: str, done: int, total: int) -> None:
        # Runs on whichever thread is building the cache; only the signal crosses.
        self._cache_progress_signals.progress.emit(f"{dataset_id}['{column}']", done, total)

    def _on_cache_progress(self, series: str, done: int, total: int) -> None:
        self._cache_progress.report(series, done, total)
        # A build on the main thread (an interactive figure's first draw)
        # blocks the event loop, so nothing would repaint until it finished;
        # let paint events through, but not the user's clicks.
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def _update_window_title(self) -> None:
        version = f"v{self.runtime.document_version}" if self.runtime.document_version else "unversioned"
        sha8 = self.runtime.manifest_sha8
        self.setWindowTitle(f"Limelight - {self.runtime.project_title} ({version}, {sha8})")

    def _build_menus(self) -> None:
        self.file_menu = self.menuBar().addMenu("&File")

        open_action = QAction("&Open Package...", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self._open_package_from_dialog)
        self.file_menu.addAction(open_action)

        open_folder_action = QAction("Open Package &Folder...", self)
        open_folder_action.setShortcut("Ctrl+Shift+O")
        open_folder_action.triggered.connect(self._open_package_folder_from_dialog)
        self.file_menu.addAction(open_folder_action)

        self.recent_menu = self.file_menu.addMenu("&Recent")
        self.file_menu.addSeparator()

        reload_action = QAction("&Reload", self)
        reload_action.setShortcut("Ctrl+R")
        reload_action.triggered.connect(self._reload_package)
        self.file_menu.addAction(reload_action)

        self.file_menu.addSeparator()

        self.export_pdf_action = QAction("Export to &PDF...", self)
        self.export_pdf_action.setShortcut("Ctrl+E")
        self.export_pdf_action.triggered.connect(self._export_story_to_pdf)
        self.file_menu.addAction(self.export_pdf_action)

        self.file_menu.addSeparator()

        document_information_action = QAction("Document &Information...", self)
        document_information_action.triggered.connect(self._show_document_information)
        self.file_menu.addAction(document_information_action)

        self.file_menu.addSeparator()

        settings_action = QAction("&Settings...", self)
        # On macOS this moves to the application menu, as Preferences.
        settings_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        settings_action.triggered.connect(self._show_settings)
        self.file_menu.addAction(settings_action)

        self._build_view_menu()

        self.help_menu = QMenu("&Help", self)
        report_issue_action = QAction("&Report an Issue...", self)
        report_issue_action.setObjectName("report-issue")
        report_issue_action.triggered.connect(self._report_issue)
        self.help_menu.addAction(report_issue_action)

        update_action = QAction("Check for &Updates...", self)
        update_action.setObjectName("check-for-updates")
        update_action.triggered.connect(self._check_for_updates)
        self.help_menu.addAction(update_action)

        self.help_menu.addSeparator()

        about_action = QAction("&About", self)
        about_action.triggered.connect(self._show_about)
        self.help_menu.addAction(about_action)

        self.help_button = QToolButton(self)
        self.help_button.setText("Help")
        self.help_button.setMenu(self.help_menu)
        self.help_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.help_button.setAutoRaise(True)
        # The menu-indicator arrow Qt adds after the text is, at menu-bar
        # size, a stray comma; the button reads as a menu without it.
        self.help_button.setStyleSheet("QToolButton::menu-indicator { image: none; }")

        self.menuBar().setCornerWidget(self.help_button, Qt.Corner.TopRightCorner)

    def _open_package_from_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Limelight Package",
            str(self.runtime.package.path.parent),
            PACKAGE_FILE_FILTER,
        )
        if path:
            self._open_package_path(path)

    def _open_package_folder_from_dialog(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self,
            "Open Limelight Package Folder",
            str(self.runtime.package.path.parent),
        )
        if path:
            self._open_package_path(path)

    def _show_settings(self) -> None:
        SettingsDialog(self).exec()

    def _reload_package(self) -> None:
        logger.info("Reloading Limelight package %s", self.runtime.package.path)
        self._open_package_path(self.runtime.package.path, error_title="Reload Limelight Package")

    def _open_package_path(self, path: str | Path, *, error_title: str = "Open Limelight Package") -> None:
        logger.info("%s: %s", error_title, path)
        if self._fetching_remote_data:
            QMessageBox.information(self, error_title, "Wait for the data being downloaded, or cancel it, first.")
            return
        try:
            package = open_limelight(path)
            manifest, _ = package.checked()
        except (FileNotFoundError, LimelightError, OSError, ss.Error) as error:
            logger.exception("%s failed while reading %s", error_title, path)
            QMessageBox.critical(self, error_title, str(error))
            return

        old_runtime = self.runtime
        new_runtime: LimelightRuntime | None = None
        try:
            new_runtime = LimelightRuntime(package, manifest, debug_timing=self.debug_timing)
            register_document_fonts(new_runtime)
            self.runtime = new_runtime
            self._update_window_title()
            self._build_central_tabs()
        except Exception as error:
            self.runtime = old_runtime
            self._update_window_title()
            if new_runtime is not None:
                new_runtime.close()
            else:
                package.close()
            logger.exception("%s failed while rebuilding the UI for %s", error_title, path)
            QMessageBox.critical(self, error_title, str(error))
            return

        self._close_figure_view_windows()
        self._close_table_view_windows()
        self._add_recent_path(package.path)
        logger.info("%s completed for %s", error_title, package.path)

        if old_runtime.package is not package:
            old_runtime.close()

        # The new document is on screen first; then its data is fetched (RV-1).
        self._fetch_remote_data()

    def _add_recent_path(self, path: str | Path) -> None:
        self._recent_paths = add_recent_package(path)
        self._update_recent_menu()

    def _build_view_menu(self) -> None:
        """A View menu for the page the story is shown on.

        These change how the document is presented to this reader, not what it
        declares. The package says what page it was written for, and a reader
        who wants it wider says so here; nothing is written back, not least
        because a package can be signed.
        """

        view_menu = self.menuBar().addMenu("&View")

        zoom_in_action = QAction("Zoom &In", self)
        zoom_in_action.setShortcuts(
            _shortcuts(QKeySequence.StandardKey.ZoomIn, "Ctrl+=", "Ctrl++")
        )
        zoom_in_action.triggered.connect(lambda: self._zoom_story(1))
        view_menu.addAction(zoom_in_action)

        zoom_out_action = QAction("Zoom &Out", self)
        zoom_out_action.setShortcuts(
            _shortcuts(QKeySequence.StandardKey.ZoomOut, "Ctrl+-", "Ctrl+_")
        )
        zoom_out_action.triggered.connect(lambda: self._zoom_story(-1))
        view_menu.addAction(zoom_out_action)

        self.reset_zoom_action = QAction("&Actual Size", self)
        self.reset_zoom_action.setShortcut(QKeySequence("Ctrl+0"))
        self.reset_zoom_action.triggered.connect(lambda: self._zoom_story(0))
        view_menu.addAction(self.reset_zoom_action)

        view_menu.addSeparator()

        self._page_width_group = QActionGroup(self)
        self._page_width_group.setExclusive(True)

        self.page_width_a4_action = QAction("&A4 Width", self)
        self.page_width_a4_action.setCheckable(True)
        self.page_width_a4_action.triggered.connect(lambda: self._set_page_width(A4_WIDTH_MM))

        self.page_width_full_action = QAction("&Full Width", self)
        self.page_width_full_action.setCheckable(True)
        self.page_width_full_action.triggered.connect(lambda: self._set_page_width(None))

        self.page_width_custom_action = QAction("&Custom Width...", self)
        self.page_width_custom_action.setCheckable(True)
        self.page_width_custom_action.triggered.connect(self._ask_for_page_width)

        for action in (
            self.page_width_a4_action,
            self.page_width_full_action,
            self.page_width_custom_action,
        ):
            self._page_width_group.addAction(action)
            view_menu.addAction(action)

        view_menu.addSeparator()

        self.continuous_page_action = QAction("&Continuous Page", self)
        self.continuous_page_action.setCheckable(True)
        self.continuous_page_action.setStatusTip(
            "One page as long as the story, rather than broken into pages when exported"
        )
        self.continuous_page_action.triggered.connect(self._set_continuous_page)
        view_menu.addAction(self.continuous_page_action)

        view_menu.addSeparator()

        restore_action = QAction("&Restore Document Page", self)
        restore_action.triggered.connect(self._restore_declared_page)
        view_menu.addAction(restore_action)

        view_menu.addSeparator()

        self.debug_ui_action = QAction("&Debug Mode", self)
        self.debug_ui_action.setCheckable(True)
        self.debug_ui_action.setShortcut(QKeySequence("Ctrl+Shift+D"))
        self.debug_ui_action.setStatusTip(
            "Show what the app is doing: samples per bucket on each plot, render times under each figure"
        )
        self.debug_ui_action.toggled.connect(self.set_debug_ui)
        view_menu.addAction(self.debug_ui_action)

        self._sync_view_menu()

    def set_debug_ui(self, enabled: bool) -> None:
        """Turn debug mode on or off everywhere: the story's figures, the
        Figures tab and every open figure window draw from the one flag."""

        if self.runtime.debug_ui == bool(enabled):
            self._sync_view_menu()
            return
        self.runtime.debug_ui = bool(enabled)
        self._sync_view_menu()
        self._on_parameter_changed()

    def _zoom_story(self, direction: int) -> None:
        if self.story_blocks is None:
            return
        self.story_blocks.zoom_by(direction)
        self._sync_view_menu()

    def _sync_view_menu(self) -> None:
        if self.story_blocks is not None:
            zoom = self.story_blocks.zoom
            self.reset_zoom_action.setText(
                "&Actual Size" if zoom == 1.0 else f"&Actual Size (now {zoom * 100:.0f}%)"
            )

        geometry = self.runtime.page_geometry
        width = geometry.width_mm
        self.page_width_full_action.setChecked(width is None)
        self.page_width_a4_action.setChecked(width == A4_WIDTH_MM)
        self.page_width_custom_action.setChecked(width is not None and width != A4_WIDTH_MM)
        if width is not None and width != A4_WIDTH_MM:
            self.page_width_custom_action.setText(f"&Custom Width... ({width:g}mm)")
        else:
            self.page_width_custom_action.setText("&Custom Width...")
        self.continuous_page_action.setChecked(geometry.height_mm is None)
        if self.debug_ui_action.isChecked() != self.runtime.debug_ui:
            self.debug_ui_action.setChecked(self.runtime.debug_ui)

    def _show_page_geometry(self, geometry: PageGeometry) -> None:
        self.runtime.page_geometry = geometry
        self._sync_view_menu()
        if self.story_blocks is not None:
            self.story_blocks.refresh_page_geometry()

    def _set_page_width(self, width_mm: float | None) -> None:
        current = self.runtime.page_geometry
        self._show_page_geometry(
            PageGeometry(
                width_mm=width_mm,
                height_mm=current.height_mm,
                margin_lr_mm=current.margin_lr_mm,
                margin_tb_mm=current.margin_tb_mm,
            )
        )

    def _ask_for_page_width(self) -> None:
        current = self.runtime.page_geometry
        starting = current.width_mm if current.width_mm is not None else A4_WIDTH_MM
        width_mm, accepted = QInputDialog.getDouble(
            self,
            "Custom Page Width",
            "Page width in millimetres, including its margins:",
            starting,
            40.0,
            2000.0,
            1,
        )
        if not accepted:
            # Leave the menu showing what is actually in force.
            self._sync_view_menu()
            return
        self._set_page_width(width_mm)

    def _set_continuous_page(self, continuous: bool) -> None:
        current = self.runtime.page_geometry
        declared = self.runtime.declared_page_geometry
        # Going back to paged uses the height the document declared, falling
        # back to A4 for a document that has only ever been continuous.
        paged_height = declared.height_mm if declared.height_mm is not None else A4_HEIGHT_MM
        self._show_page_geometry(
            PageGeometry(
                width_mm=current.width_mm,
                height_mm=None if continuous else paged_height,
                margin_lr_mm=current.margin_lr_mm,
                margin_tb_mm=current.margin_tb_mm,
            )
        )

    def _restore_declared_page(self) -> None:
        self._show_page_geometry(self.runtime.declared_page_geometry)

    def _update_recent_menu(self) -> None:
        # A package opened earlier may have been moved or deleted since, so
        # the list is pruned each time the menu is built, not only at startup.
        self._recent_paths = load_recent_packages()
        self.recent_menu.clear()
        if not self._recent_paths:
            empty_action = QAction("No Recent Packages", self)
            empty_action.setEnabled(False)
            self.recent_menu.addAction(empty_action)
            return

        for path in self._recent_paths:
            action = QAction(path, self)
            action.triggered.connect(
                lambda checked=False, recent_path=path: self._open_package_path(recent_path)
            )
            self.recent_menu.addAction(action)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About Limelight",
            f"Limelight {updates.current_version()}\n"
            f"Installed via {updates.describe_install(updates.install_kind())}\n\n"
            f"Current project: {self.runtime.project_title}",
        )

    def _check_for_updates(self) -> None:
        self._begin_wait_state("Checking for updates...")
        task = UpdateCheckTask()
        task.signals.finished.connect(self._show_update_check_result)
        QThreadPool.globalInstance().start(task)

    def _show_update_check_result(self, outcome: object) -> None:
        self._end_wait_state()
        current = updates.current_version()
        if isinstance(outcome, Exception):
            QMessageBox.warning(self, "Check for Updates", f"Could not check for updates.\n\n{outcome}")
            return
        release = outcome
        if not updates.is_newer(release.version, current):
            QMessageBox.information(
                self,
                "Check for Updates",
                f"Limelight {current} is the latest version.",
            )
            return
        UpdateDialog(self, release=release, current=current, kind=updates.install_kind()).exec()

    def _show_document_information(self) -> None:
        show_document_information(self, self.runtime)

    def _export_story_to_pdf(self) -> None:
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Export Story to PDF",
            str(default_pdf_path(self.runtime.package.path)),
            "PDF documents (*.pdf)",
        )
        if not selected:
            return

        destination = Path(selected)
        if destination.suffix.lower() != ".pdf":
            destination = destination.with_suffix(".pdf")

        try:
            figure_options = FigurePdfOptions.from_settings(load_settings().get("pdf", {}))
        except (TypeError, ValueError) as error:
            QMessageBox.warning(self, "Export to PDF", f"The PDF settings in limelight-setting.json are not usable:\n{error}")
            return

        progress = QProgressDialog("Rendering story...", "Cancel", 0, 0, self)
        progress.setWindowTitle("Export to PDF")
        progress.setWindowModality(Qt.WindowModality.ApplicationModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)

        def report_figure_progress(number: int, total: int) -> bool:
            if progress.wasCanceled():
                return False
            # One extra step covers laying the document out and writing the file.
            progress.setMaximum(total + 1)
            progress.setLabelText(f"Rendering figure {number} of {total}...")
            progress.setValue(number - 1)
            QApplication.processEvents()
            return True

        start_time = self.runtime.timing.start()
        try:
            write_story_pdf(
                self.runtime,
                destination,
                figure_options=figure_options,
                on_figure_progress=report_figure_progress,
            )
        except PdfExportError as error:
            progress.close()
            if not progress.wasCanceled():
                QMessageBox.warning(self, "Export to PDF", str(error))
            return
        except (LimelightError, ValueError, OSError, ss.Error) as error:
            progress.close()
            logger.exception("Could not export the story to PDF")
            QMessageBox.critical(
                self,
                "Export to PDF",
                f"Could not export the story to PDF:\n{error}",
            )
            return

        progress.close()
        self.runtime.timing.log(
            "story.pdf.export",
            start_time,
            [("path", str(destination))],
        )
        self.statusBar().showMessage(f"Exported story to {destination}", 8000)

    def _report_issue(self) -> None:
        comment, accepted = QInputDialog.getMultiLineText(
            self,
            "Report Issue",
            "Comment",
        )
        if not accepted:
            return

        QApplication.processEvents()
        try:
            report_path = self._write_issue_report(comment)
        except OSError as error:
            logger.exception("Could not save issue report")
            QMessageBox.critical(self, "Report Issue", f"Could not save issue report:\n{error}")
            return

        logger.info("Issue report saved to %s", report_path)
        QMessageBox.information(self, "Report Issue", f"Saved local issue report:\n{report_path}")

    def _write_issue_report(self, comment: str) -> Path:
        captured_at = datetime.now().astimezone()
        timestamp = captured_at.isoformat(timespec="seconds")
        filename_timestamp = captured_at.strftime("%Y%m%dT%H%M%S%f%z")
        report_dir = log_file_path().parent / "issue-reports"
        report_dir.mkdir(parents=True, exist_ok=True)

        report_path = report_dir / f"issue-report-{filename_timestamp}.json"
        report = {
            "captured_at": timestamp,
            "comment": comment,
            "project_title": self.runtime.project_title,
            "package_path": str(self.runtime.package.path),
            "active_tab": self._active_tab_name(),
            "window": {
                "title": self.windowTitle(),
                "width": self.width(),
                "height": self.height(),
            },
            "screenshot": {
                "media_type": "image/png",
                "encoding": "base64",
                "data": _pixmap_png_base64(self.grab()),
            },
        }
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report_path

    def _active_tab_name(self) -> str | None:
        if self.tabs is None:
            return None
        index = self.tabs.currentIndex()
        return self.tabs.tabText(index) if index >= 0 else None

    def _begin_wait_state(self, message: str) -> None:
        self.statusBar().showMessage(message)
        if not self._busy_cursor_active:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            self._busy_cursor_active = True
        QApplication.processEvents()

    def _end_wait_state(self) -> None:
        if self._busy_cursor_active:
            QApplication.restoreOverrideCursor()
            self._busy_cursor_active = False
        self.statusBar().clearMessage()

    def closeEvent(self, event: Any) -> None:
        if self._dbg_server is not None:
            self._dbg_server.stop()
            self._dbg_server = None
        if self.story_blocks is not None:
            self.story_blocks.dispose()
            self.story_blocks = None
        self._close_figure_view_windows()
        self._close_table_view_windows()
        self.runtime.close()
        super().closeEvent(event)
