from __future__ import annotations

import functools
import base64
import calendar
import html
import io
import json
import logging
import signal
import sys
from dataclasses import dataclass
from datetime import date, datetime
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any, Callable, Mapping, Sequence

import matplotlib
import numpy as np

matplotlib.use("qtagg")

import matplotlib.dates as mdates
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.collections import PatchCollection
from matplotlib.figure import Figure as MatplotlibFigure
from matplotlib.patches import Polygon
from matplotlib.ticker import FixedFormatter, FixedLocator, FuncFormatter, LogLocator, MultipleLocator, NullFormatter
from PySide6.QtCore import (
    QBuffer,
    QEvent,
    QEventLoop,
    QByteArray,
    QIODevice,
    QObject,
    QPoint,
    QProcess,
    QRect,
    QRunnable,
    Qt,
    QtMsgType,
    QSettings,
    QSize,
    QSignalBlocker,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
    qInstallMessageHandler,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QKeySequence,
    QCursor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QFontInfo,
    QGuiApplication,
    QColor,
    QFontMetrics,
    QIcon,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMainWindow,
    QMessageBox,
    QAbstractItemView,
    QPlainTextEdit,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QToolBar,
    QToolButton,
    QToolTip,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import panel_render
from . import refs
from .app import (
    CSS_PIXELS_PER_INCH,
    DEFAULT_PAGE_HEIGHT_MM,
    DEFAULT_PAGE_WIDTH_MM,
    MM_PER_INCH,
    STORY_FIGURE_CSS,
    STORY_IMAGE_CSS,
    LimelightRuntime,
    PageGeometry,
    StoryFigureEntry,
    StorySection,
    StorySpacing,
    TablePreview,
    TimingProbe,
    CategoryAxis,
    CategoryError,
    _to_float,
    axis_label,
    axis_scale,
    figure_controls,
    figure_aspect,
    figure_spec_label,
    figure_width_px,
    table_view_cell_styles,
    table_view_column_alignment,
    table_view_column_formats,
    table_view_column_width,
    table_view_header_styles,
    table_view_row_limit,
    story_rhythm_css,
    story_run_edge_css,
    story_typography_css,
)
from .typography import (
    MATHS_FONTS,
    FigureText,
    ResolvedFont,
    TextStyle,
    Typography,
    figure_face_in_use,
    figure_font_file,
    register_fonts_with_matplotlib,
    register_fonts_with_qt,
    resolve_fonts,
)
from .semantic import (
    control_parameter_data_type_kind,
    control_parameter_data_type_payload,
    control_parameter_default_min_max,
)
from .logging_config import configure_logging, log_file_path
from .pdf_export import (
    COVER_ACCENT_COLOUR,
    COVER_BACKGROUND,
    COVER_DATE_COLOUR,
    COVER_TEXT_COLOUR,
    COVER_TITLE_COLOUR,
    FigurePdfOptions,
    PdfExportError,
    StoryPdfRenderers,
    default_pdf_path,
    rasterize_large_artists,
    write_story_pdf,
)
from .qt_downloads import RemoteDataBar, SettingsDialog, fetch_remote_files
from .remote_files import RemoteFileNotDownloaded
from .date_axis import format_date_axis, format_month_ordinal_axis
from .settings import load_settings
from . import updates
from .metadata import metadata_entries
from .reader import PACKAGE_SUFFIXES, LimelightError, LimelightPackage, open_limelight
from .semantic import (
    axis_data_type_kind,
    axis_data_type_signature,
    axis_limit_shape,
    is_axis_limit_payload,
    optional_field,
    validate_manifest_semantics,
)

try:
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
except ImportError:
    QWebEnginePage = object
    QWebEngineSettings = None
    QWebEngineView = None

try:
    from markdown_it import MarkdownIt
    from mdit_py_plugins.dollarmath import dollarmath_plugin

    from .story_markdown import StoryMarkdownRenderer, story_image_references
except ImportError:
    MarkdownIt = None
    dollarmath_plugin = None
    StoryMarkdownRenderer = None

# MathJax ships with Limelight, with the fonts it sets maths in, so a story's
# maths is set without a network (see assets/mathjax/README.md).
MATHJAX_DIR = Path(__file__).resolve().parent / "assets" / "mathjax"
MATHJAX_SCRIPT = (MATHJAX_DIR / "mathjax" / "tex-svg.js").as_uri()
MATHJAX_FONTS = (MATHJAX_DIR / "fonts").as_uri()
STORY_TEXT_MIN_HEIGHT = 44

# A package is a folder while it is being authored and an archive once it is
# distributed, so both shapes need an entry point in the UI. A file dialog
# cannot offer both at once, hence the separate folder command.
PACKAGE_FILE_FILTER = (
    "Limelight packages (" + " ".join(f"*{suffix}" for suffix in PACKAGE_SUFFIXES) + ");;All files (*)"
)


# The packages this reader has opened, most recent first. They are kept in
# QSettings, shared by the window's File > Recent menu and the startup
# dialog, and a path that has since been moved or deleted is dropped rather
# than offered: a recent entry is a thing to open, not a record of history.
RECENT_PACKAGES_KEY = "recentPackages"
MAX_RECENT_PACKAGES = 10


def load_recent_packages() -> list[str]:
    """The recent packages that are still on disk, pruning any that are not."""

    settings = QSettings()
    stored = settings.value(RECENT_PACKAGES_KEY, [])
    if isinstance(stored, str):
        stored = [stored]
    paths = [str(path) for path in stored]
    present = [path for path in paths if Path(path).exists()]
    if present != paths:
        _store_recent_packages(present)
    return present


def add_recent_package(path: str | Path) -> list[str]:
    """Put `path` at the head of the recents; returns the list as it now stands."""

    resolved = str(Path(path).resolve())
    paths = [recent for recent in load_recent_packages() if recent != resolved]
    paths.insert(0, resolved)
    del paths[MAX_RECENT_PACKAGES:]
    _store_recent_packages(paths)
    return paths


def _store_recent_packages(paths: list[str]) -> None:
    settings = QSettings()
    settings.setValue(RECENT_PACKAGES_KEY, paths)
    settings.sync()


@dataclass(frozen=True)
class StoryFigureViewState:
    figure_view_id: str
    figure_id: str
    index: int | None = None
    actions: tuple[dict[str, Any], ...] = ()


def _figure_view_state_from_payload(runtime: LimelightRuntime, payload: Any) -> StoryFigureViewState | None:
    figure_view_id = payload["figureView"]
    figure_view = runtime.figure_view_by_id(figure_view_id)
    return StoryFigureViewState(
        figure_view_id=figure_view_id,
        figure_id=figure_view["ref"],
        index=runtime.figure_view_number(figure_view),
        actions=tuple(figure_view["actions"]),
    )


def _figure_view_state_from_block(runtime: LimelightRuntime, block: Any) -> StoryFigureViewState | None:
    if "figureView" in block:
        return _figure_view_state_from_payload(runtime, block)
    return None


def _story_figure_view_states(runtime: LimelightRuntime, blocks: Sequence[Any]) -> list[StoryFigureViewState]:
    states: list[StoryFigureViewState] = []
    for block in blocks:
        state = _figure_view_state_from_block(runtime, block)
        if state is not None:
            states.append(state)
    return states


# The figure view a Figures-tab row stands for, where the row is a view rather
# than the spec above it.
FIGURE_VIEW_ID_ROLE = Qt.UserRole + 1

# The sizes a story zooms through, either side of 1.0.
STORY_ZOOM_STEPS = (0.5, 0.67, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)

# Ctrl with any of these zooms the story. `Equal` is the unshifted key most
# keyboards put `+` on, and is what people actually press.
def _zoom_direction_of_wheel(event: Any) -> int | None:
    """+1/-1 for a Ctrl+wheel step, None for an ordinary (scrolling) wheel."""
    if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
        return None
    return 1 if event.angleDelta().y() > 0 else -1


STORY_ZOOM_KEYS = {
    Qt.Key.Key_Plus: 1,
    Qt.Key.Key_Equal: 1,
    Qt.Key.Key_Minus: -1,
    Qt.Key.Key_Underscore: -1,
    Qt.Key.Key_0: 0,
}

A4_WIDTH_MM = DEFAULT_PAGE_WIDTH_MM
A4_HEIGHT_MM = DEFAULT_PAGE_HEIGHT_MM

APP_ICON_PATH = Path(__file__).resolve().parent / "assets" / "limelight-icon.svg"
WINDOWS_APP_USER_MODEL_ID = "Limelight.ProjectViewer"
logger = logging.getLogger(__name__)
_qt_message_handler_installed = False
_previous_qt_message_handler: Callable[..., object] | None = None
_owned_application: QApplication | None = None


def _ensure_application() -> tuple[QApplication, bool]:
    """Return the QApplication, creating it if this module has not already.

    The second element says whether we created it, and so whether we are the
    ones responsible for running the event loop. It has to be tracked across
    calls because the startup package prompt needs an application before the
    main window is built.
    """

    global _owned_application

    app = QApplication.instance()
    if app is not None:
        return app, app is _owned_application

    configure_logging()
    _install_qt_message_handler()
    _set_windows_app_user_model_id()

    app = QApplication(sys.argv[:1])
    QApplication.setOrganizationName("Limelight")
    QApplication.setApplicationName("Limelight")
    # The desktop entry the installers ship is limelight.desktop; naming it
    # lets a Wayland shell, which ignores window icons, find the icon and
    # group the windows by that entry.
    QApplication.setDesktopFileName("limelight")

    icon = _application_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    _owned_application = app
    _configure_figure_typography()
    return app, True


_figure_typography_configured = False


def _configure_figure_typography() -> None:
    """The matplotlib baseline under a document's typography.

    Each kind of figure text is set from the document's typography block
    where it is drawn (see FigureText), not through rcParams, which are
    process-wide. What is set here is the floor for anything a drawing
    function does not reach - the default face is the default typography's
    stack, registered from the files Limelight ships - and it is done once,
    for the process.
    """

    global _figure_typography_configured
    if _figure_typography_configured:
        return
    _figure_typography_configured = True
    default_typography = Typography()
    default_fonts = resolve_fonts({"story": {}}, None)
    register_fonts_with_matplotlib(default_fonts, default_typography)
    matplotlib.rcParams.update(
        {
            "font.size": default_typography.body.size_pt,
            "font.family": "sans-serif",
            "font.sans-serif": [*default_typography.body.families(default_fonts), "DejaVu Sans"],
            "axes.titlesize": "medium",
            "axes.titleweight": "bold",
            "axes.labelsize": "small",
            "xtick.labelsize": "small",
            "ytick.labelsize": "small",
            "legend.fontsize": "small",
            # matplotlib's default minus is U+2212, which some faces lack, so
            # negative tick labels came out as boxes (a "Glyph 8722 missing"
            # warning per figure). A hyphen-minus is in every font and reads
            # the same at tick size.
            "axes.unicode_minus": False,
        }
    )


def register_document_fonts(runtime: LimelightRuntime) -> None:
    """Make a document's fonts known to matplotlib and Qt before anything of it is drawn.

    Called wherever a runtime is made for the app. The story's web view
    needs nothing here: its stylesheet names the files itself.
    """

    _configure_figure_typography()
    register_fonts_with_matplotlib(runtime.fonts, runtime.typography)
    register_fonts_with_qt(runtime.fonts)


class StartupPackageDialog(QDialog):
    """Asks which package to open when Limelight is launched without one.

    Launching from a desktop shortcut gives us no window, and therefore no File
    menu, so this is the only place a folder package can be reached in that
    case. The packages this reader last had open are offered first, since
    launching with no path usually means going back to one of them; archives
    come next because that is the shape packages are shipped in.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Open Limelight Package")
        self.setWindowIcon(_application_icon())
        # Wide enough that a recent package's folder is readable beside its name.
        self.setMinimumWidth(520)
        self.selected_path: str | None = None

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        heading = QLabel("Open a Limelight package")
        heading.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(heading)

        description = QLabel(
            "Choose a .limelight or .ll package file, or the folder of a package you are working on."
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        self.recent_list: QListWidget | None = None
        recent_paths = load_recent_packages()
        if recent_paths:
            recent_label = QLabel("Recent packages")
            recent_label.setStyleSheet("font-weight: 600;")
            layout.addWidget(recent_label)

            self.recent_list = QListWidget()
            # The list is as tall as it needs to be, up to six packages;
            # the rest are scrolled to. A path too long for the width is
            # elided rather than scrolled sideways, and is there in full on
            # hover.
            self.recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.recent_list.setTextElideMode(Qt.TextElideMode.ElideRight)
            for path in recent_paths:
                # The name is what a reader recognises; the folder it sits in
                # tells two packages of the same name apart.
                item = QListWidgetItem(f"{Path(path).name}  -  {_shorten_home(Path(path).parent)}")
                item.setData(Qt.ItemDataRole.UserRole, path)
                item.setToolTip(path)
                self.recent_list.addItem(item)
            self.recent_list.setCurrentRow(0)
            rows = min(len(recent_paths), 6)
            self.recent_list.setFixedHeight(
                rows * self.recent_list.sizeHintForRow(0) + 2 * self.recent_list.frameWidth()
            )
            self.recent_list.itemActivated.connect(self._choose_recent)
            self.recent_list.itemDoubleClicked.connect(self._choose_recent)
            layout.addWidget(self.recent_list)

            open_recent_button = QPushButton("Open Recent")
            open_recent_button.setDefault(True)
            open_recent_button.clicked.connect(self._open_selected_recent)
            layout.addWidget(open_recent_button)

        file_button = QPushButton("Open Package File...")
        file_button.setDefault(self.recent_list is None)
        file_button.clicked.connect(self._choose_file)
        layout.addWidget(file_button)

        folder_button = QPushButton("Open Package Folder...")
        folder_button.clicked.connect(self._choose_folder)
        layout.addWidget(folder_button)

        quit_button = QPushButton("Quit")
        quit_button.clicked.connect(self.reject)
        layout.addWidget(quit_button)

    def _choose_recent(self, item: QListWidgetItem) -> None:
        self.selected_path = str(item.data(Qt.ItemDataRole.UserRole))
        self.accept()

    def _open_selected_recent(self) -> None:
        if self.recent_list is None:
            return
        item = self.recent_list.currentItem()
        if item is not None:
            self._choose_recent(item)

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Limelight Package",
            "",
            PACKAGE_FILE_FILTER,
        )
        if path:
            self.selected_path = path
            self.accept()

    def _choose_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Open Limelight Package Folder")
        if path:
            self.selected_path = path
            self.accept()


def _shorten_home(path: Path) -> str:
    """A path with the reader's home directory written as `~`, as a shell would."""

    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def prompt_for_package_path() -> str | None:
    """Ask which package to open, for launches that were given no path."""

    _ensure_application()
    dialog = StartupPackageDialog()
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return dialog.selected_path


def story_pdf_renderers(
    runtime: LimelightRuntime,
    figure_options: FigurePdfOptions | None = None,
) -> StoryPdfRenderers:
    """Build the rendering callables a story PDF export needs.

    Shared by the app's File -> Export to PDF and by ``limelight-cli pdf`` so the
    two produce the same document.
    """

    options = figure_options if figure_options is not None else FigurePdfOptions()

    # `limelight-cli pdf` reaches here with no window having registered the
    # document's fonts, and the figures need them.
    _configure_figure_typography()
    register_fonts_with_matplotlib(runtime.fonts, runtime.typography)

    def figure_view_state_for_block(block: Any) -> StoryFigureViewState | None:
        return _figure_view_state_from_block(runtime, block)

    def render_figure_pdf(
        *,
        figure_id: str,
        output_path: Path,
        figure_view_index: int | None,
        figure_view_actions: Sequence[dict[str, Any]],
        parameter_values: dict[str, Any],
        width: int,
        height: int,
    ) -> Path:
        return _render_static_figure_view_pdf(
            runtime,
            figure_id,
            output_path,
            figure_view_index=figure_view_index,
            figure_view_actions=figure_view_actions,
            parameter_values=parameter_values,
            width=width,
            height=height,
            rasterize_above_points=options.rasterize_above_points,
            raster_dpi=options.raster_dpi,
        )

    return StoryPdfRenderers(
        figure_view_state_for_block=figure_view_state_for_block,
        render_figure_pdf=render_figure_pdf,
    )


@contextmanager
def _interrupt_closes(window: "LimelightWindow") -> Any:
    """Make Ctrl-C in the launching terminal close the window.

    Python runs a signal handler between bytecodes, and Qt's event loop is C++,
    so a handler installed here would not run until the loop happened to return
    to Python - which, with nothing else happening, is never. A short repeating
    timer gives the interpreter that chance a few times a second.

    Closing the window rather than quitting the application means the usual
    shutdown runs, so the package is closed and an extracted archive is cleaned
    up instead of being left in the temporary directory. A second Ctrl-C gives
    up on that and lets the default handler kill the process, for the case
    where shutting down is itself what is stuck.
    """

    previous_handler = signal.getsignal(signal.SIGINT)
    interrupted = False

    def handle_interrupt(signum: int, frame: Any) -> None:
        nonlocal interrupted
        if interrupted:
            logger.warning("Interrupted again while closing; exiting immediately")
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            raise KeyboardInterrupt

        interrupted = True
        logger.info("Interrupted; closing Limelight")
        window.close()

    signal.signal(signal.SIGINT, handle_interrupt)
    wakeup_timer = QTimer()
    wakeup_timer.timeout.connect(lambda: None)
    wakeup_timer.start(200)
    try:
        yield
    finally:
        wakeup_timer.stop()
        signal.signal(signal.SIGINT, previous_handler)


def run_qt_app(
    package: LimelightPackage,
    manifest: dict[str, Any],
    *,
    debug_timing: bool = False,
    dbg_server_port: int | None = None,
) -> None:
    logger.info("Starting Limelight Qt application for %s", package.path)
    app, owns_app = _ensure_application()

    window = LimelightWindow(package, manifest, debug_timing=debug_timing, dbg_server_port=dbg_server_port)
    window.resize(1120, 760)
    window.show()
    logger.info("Limelight main window shown for %s", package.path)

    if owns_app:
        with _interrupt_closes(window):
            app.exec()
        logger.info("Limelight Qt event loop exited")


def _install_qt_message_handler() -> None:
    global _previous_qt_message_handler, _qt_message_handler_installed
    if _qt_message_handler_installed:
        return

    _previous_qt_message_handler = qInstallMessageHandler(_log_qt_message)
    _qt_message_handler_installed = True


def _log_qt_message(mode: QtMsgType, context: object, message: str) -> None:
    level = {
        QtMsgType.QtDebugMsg: logging.DEBUG,
        QtMsgType.QtInfoMsg: logging.INFO,
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }.get(mode, logging.ERROR)
    location = _qt_message_location(context)
    if location:
        logger.log(level, "Qt: %s (%s)", message, location)
    else:
        logger.log(level, "Qt: %s", message)

    if _previous_qt_message_handler is not None:
        _previous_qt_message_handler(mode, context, message)


def _qt_message_location(context: object) -> str:
    try:
        file = context.file
    except AttributeError:
        file = None
    try:
        line = context.line
    except AttributeError:
        line = None
    try:
        function = context.function
    except AttributeError:
        function = None
    parts = []
    if file:
        parts.append(str(file))
    if line:
        parts.append(str(line))
    if function:
        parts.append(str(function))
    return ":".join(parts)


def _set_windows_app_user_model_id() -> None:
    if sys.platform != "win32":
        return

    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_USER_MODEL_ID)
    except Exception as error:
        logger.warning("Could not set Windows AppUserModelID: %s", error)


# The sizes a window icon is published at. An SVG icon draws at any size but
# advertises none, and Qt's X11 backend hands the window system only the
# sizes an icon advertises - so a bare SVG icon reaches the taskbar as no
# icon at all, and GNOME shows its placeholder.
_ICON_SIZES = (16, 22, 24, 32, 48, 64, 128, 256)


def _application_icon() -> QIcon:
    source = QIcon(str(APP_ICON_PATH))
    if source.isNull():
        logger.warning("Limelight application icon could not be loaded from %s", APP_ICON_PATH)
        return source
    icon = QIcon()
    for size in _ICON_SIZES:
        icon.addPixmap(source.pixmap(QSize(size, size)))
    return icon


class StoryTextPanel(QWidget):
    anchorRequested = Signal(str)
    zoomRequested = Signal(int)

    def __init__(self, runtime: LimelightRuntime, worker_pool: QThreadPool) -> None:
        super().__init__()
        self._active = True
        self._blocks_key: tuple[str, ...] | None = None
        self._render_request_id = 0
        self.runtime = runtime
        self.timing = runtime.timing
        self.worker_pool = worker_pool
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(STORY_TEXT_MIN_HEIGHT)

        self.web_view: Any | None = None
        self.fallback: QTextBrowser | None = None
        self.render_markdown = False
        # The document's height in its own CSS pixels, as last measured.
        self._content_height: int | None = None

        # Reflows arrive in bursts - a resize drag, or MathJax finishing one
        # equation at a time - so measurements are coalesced.
        self._height_timer = QTimer(self)
        self._height_timer.setSingleShot(True)
        self._height_timer.setInterval(50)
        self._height_timer.timeout.connect(self._update_content_height)


        if QWebEngineView is not None and MarkdownIt is not None and dollarmath_plugin is not None:
            self.render_markdown = True
            self.web_view = QWebEngineView()
            self._page = StoryWebPage(self.web_view)
            self._page.linkClicked.connect(self._on_link_clicked)
            # A story block is sized to its content, so anything that reflows
            # it has to re-measure. MathJax typesetting and image decoding both
            # finish after the load does, and a window resize changes the
            # column width without any load at all.
            self._page.contentsSizeChanged.connect(self._request_content_height_update)
            self.web_view.setPage(self._page)
            # Chromium zooms the view under the cursor on Ctrl+wheel, which
            # would zoom one block of a document and leave the rest alone. The
            # gesture is caught here and handed to the story, which applies it
            # to every block at once.
            self._install_wheel_filter()
            # Stories inline their images as data URLs, and setHtml cannot
            # carry more than about 2 MB, so the document is loaded from a file
            # instead. That makes it local content, which cannot reach a
            # remote image a story links to unless it is allowed to.
            settings = self.web_view.page().settings()
            settings.setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
            )
            # A block is sized to its content, so a scrollbar here is always a
            # symptom rather than something to use - including the moment
            # between a block loading and its first measurement landing.
            settings.setAttribute(QWebEngineSettings.WebAttribute.ShowScrollBars, False)
            self.web_view.setMinimumSize(0, 0)
            self.web_view.setFixedHeight(STORY_TEXT_MIN_HEIGHT)
            self.web_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
            self.web_view.loadFinished.connect(self._schedule_content_height_update)
            layout.addWidget(self.web_view)
        else:
            self.fallback = QTextBrowser()
            self.fallback.setReadOnly(True)
            self.fallback.setMinimumSize(0, 0)
            self.fallback.setFixedHeight(STORY_TEXT_MIN_HEIGHT)
            self.fallback.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
            layout.addWidget(self.fallback)

    def set_blocks(self, blocks: Sequence[Any]) -> None:
        start_time = self.timing.start()
        blocks_key = tuple(_story_text_block_key(block) for block in blocks)
        if self._blocks_key == blocks_key:
            self.timing.log(
                "story.markdown.skip",
                start_time,
                [("blocks", len(blocks))],
            )
            return
        self._blocks_key = blocks_key
        self._content_height = None
        self._render_request_id += 1
        self.setVisible(True)
        task = StoryMarkdownRenderTask(
            request_id=self._render_request_id,
            blocks=list(blocks),
            blocks_key=blocks_key,
            render_markdown=self.render_markdown,
            timing=self.timing,
            runtime=self.runtime,
        )
        task.signals.finished.connect(self._apply_rendered_blocks)
        self.worker_pool.start(task)
        self.timing.log(
            "story.markdown.schedule",
            start_time,
            [("blocks", len(blocks))],
        )

    def _apply_rendered_blocks(self, result: object) -> None:
        if not isinstance(result, StoryMarkdownRenderResult):
            return
        if not self._active:
            return
        if result.request_id != self._render_request_id:
            return
        if result.blocks_key != self._blocks_key:
            return

        start_time = self.timing.start()
        if not result.has_content:
            self.setVisible(False)
            self.timing.log(
                "story.markdown.apply",
                start_time,
                [
                    ("blocks", result.block_count),
                    ("chars", result.char_count),
                    ("status", "empty"),
                ],
            )
            return

        self.setVisible(True)
        if self.web_view is not None:
            html_start_time = self.timing.start()
            self.setFixedHeight(STORY_TEXT_MIN_HEIGHT)
            self.web_view.setFixedHeight(STORY_TEXT_MIN_HEIGHT)
            self._load_story_html(_story_html(result.html_body, self.runtime))
            self.timing.log(
                "story.markdown.set_html",
                html_start_time,
                [
                    ("blocks", result.block_count),
                    ("chars", result.char_count),
                ],
            )
            self.timing.log(
                "story.markdown.apply",
                start_time,
                [
                    ("blocks", result.block_count),
                    ("chars", result.char_count),
                ],
            )
            return

        if self.fallback is not None:
            text_start_time = self.timing.start()
            self.fallback.setPlainText(result.plain_text)
            self._set_content_height(self.fallback.document().size().height() + 18)
            self.timing.log(
                "story.markdown.set_plain_text",
                text_start_time,
                [
                    ("blocks", result.block_count),
                    ("chars", result.char_count),
                ],
            )
        self.timing.log(
            "story.markdown.apply",
            start_time,
            [
                ("blocks", result.block_count),
                ("chars", result.char_count),
            ],
        )

    def _install_wheel_filter(self) -> None:
        if self.web_view is None:
            return
        # The widget that receives the wheel is a child the view creates for
        # itself, and it does not exist the instant the view does.
        proxy = self.web_view.focusProxy()
        if proxy is None:
            QTimer.singleShot(100, self._install_wheel_filter)
            return
        proxy.installEventFilter(self)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if not (event.type() in (QEvent.Type.Wheel, QEvent.Type.KeyPress)):
            return super().eventFilter(watched, event)
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return super().eventFilter(watched, event)

        if event.type() == QEvent.Type.Wheel:
            self.zoomRequested.emit(_zoom_direction_of_wheel(event))
            return True

        # Chromium zooms the focused view on these, which would zoom one block.
        direction = STORY_ZOOM_KEYS.get(event.key())
        if direction is None:
            return super().eventFilter(watched, event)
        self.zoomRequested.emit(direction)
        return True

    def set_zoom(self, factor: float) -> None:
        if self.web_view is None:
            return
        if self.web_view.page().zoomFactor() == factor:
            return
        self.web_view.page().setZoomFactor(factor)
        # A measured page zoomed is the same page seen closer: the document
        # keeps its CSS size, so its height on screen is known now, without
        # a round trip through the page. Sizing it at once means the column
        # is laid out once, rather than jumping as each run reports in. The
        # measurement still follows, for a page whose width does not zoom.
        if self._content_height is not None:
            self._apply_content_height(self._content_height, factor)
        self._request_content_height_update()

    def _on_link_clicked(self, url: QUrl) -> None:
        if url.host() == STORY_ANCHOR_HOST:
            self.anchorRequested.emit(url.path().lstrip("/"))
            return
        if not url.isLocalFile():
            QDesktopServices.openUrl(url)

    def _load_story_html(self, document_html: str) -> None:
        """Load the story document from a file rather than through setHtml.

        The file has to outlive the call, because loading is asynchronous, so
        the staging directory lives as long as the panel does.
        """

        if self.web_view is None:
            return

        source = _story_staging_file(f"block-{id(self):x}.html")
        source.write_text(document_html, encoding="utf-8")
        self.web_view.load(QUrl.fromLocalFile(str(source)))

    def dispose(self) -> None:
        self._active = False
        self._render_request_id += 1
        self.web_view = None
        self.fallback = None
        _story_staging_file(f"block-{id(self):x}.html").unlink(missing_ok=True)

    def _request_content_height_update(self, *args: Any) -> None:
        if self._active:
            self._height_timer.start()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        # Only width matters: it is what reflows the text. Reacting to height
        # would chase the change this panel just made itself.
        if event.oldSize().width() != event.size().width():
            self._request_content_height_update()

    def _schedule_content_height_update(self) -> None:
        if not self._active:
            return
        self._update_content_height()
        QTimer.singleShot(150, self._update_content_height)
        QTimer.singleShot(800, self._update_content_height)
        QTimer.singleShot(2000, self._update_content_height)

    def _update_content_height(self) -> None:
        if not self._active or self.web_view is None:
            return

        script = """
(() => {
  if (!document.body) {
    return 0;
  }

  // body is display:flow-root, so no child margin escapes it and its own
  // border box is the whole document. documentElement would be wrong here:
  // it never reports less than the viewport, so a block could grow but
  // never shrink again.
  return Math.ceil(document.body.getBoundingClientRect().height);
})()
"""
        self.web_view.page().runJavaScript(script, self._set_content_height)

    def _set_content_height(self, height: Any) -> None:
        if not self._active:
            return

        try:
            content_height = int(float(height))
        except (TypeError, ValueError):
            content_height = STORY_TEXT_MIN_HEIGHT

        self._content_height = content_height
        zoom = self.web_view.page().zoomFactor() if self.web_view is not None else 1.0
        self._apply_content_height(content_height, zoom)

    def _apply_content_height(self, content_height: int, zoom: float) -> None:
        # No upper bound: a text run is as tall as it needs to be, and the
        # story scrolls as a whole. Capping it clipped any block holding an
        # image, which is taller than a run of prose ever was.
        # The document reports CSS pixels, which stop being widget pixels the
        # moment the page is zoomed.
        panel_height = max(STORY_TEXT_MIN_HEIGHT, int(round(content_height * zoom)) + 4)
        if self.height() == panel_height:
            return

        self.setFixedHeight(panel_height)
        if self.web_view is not None:
            self.web_view.setFixedHeight(panel_height)
        if self.fallback is not None:
            self.fallback.setFixedHeight(panel_height)


_story_staging: TemporaryDirectory | None = None


def _story_staging_file(name: str) -> Path:
    """A path under one staging directory shared by every story block.

    Each block is loaded from a file rather than through setHtml, which cannot
    carry the data URLs the images become. One directory for all of them keeps
    a killed process from leaving a dozen behind, and TemporaryDirectory
    removes it on a normal exit.
    """

    global _story_staging

    if _story_staging is None:
        _story_staging = TemporaryDirectory(prefix="limelight-story-")
    return Path(_story_staging.name) / name


def _plain_text_html(text: str) -> str:
    escaped = html.escape(text).replace("\n", "<br>")
    return f"<p>{escaped}</p>"


class StoryWebPage(QWebEnginePage):
    """A story page that never navigates itself.

    The story panel renders each run of prose into its own document, so an
    in-page fragment cannot reach a figure that lives in another widget.
    Clicks are handed back to the panel, which scrolls the right widget into
    view instead. External links would otherwise replace the story with a web
    page, so they go to the browser.
    """

    linkClicked = Signal(QUrl)

    def acceptNavigationRequest(self, url: QUrl, navigation_type: Any, is_main_frame: bool) -> bool:
        if navigation_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            self.linkClicked.emit(url)
            return False
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


# Cross-reference links in the story panel are addressed to this host so the
# panel can intercept the click. Nothing is ever fetched from it.
STORY_ANCHOR_HOST = "limelight.internal"


def story_markdown_renderer(
    runtime: LimelightRuntime,
    *,
    intercept_anchors: bool = False,
) -> StoryMarkdownRenderer:
    """The story renderer, wired to resolve images out of the package.

    The story panel and the PDF exporter both use this, so an image renders
    identically on screen and on the page. They differ over cross-reference
    links: a PDF keeps real fragments, which its reader can follow, while the
    panel needs them rewritten into something it can intercept.
    """

    anchor_href = (
        (lambda anchor: f"https://{STORY_ANCHOR_HOST}/{anchor}") if intercept_anchors else None
    )
    return StoryMarkdownRenderer(
        runtime.image_data_url,
        runtime.image_number,
        runtime.image_anchor,
        anchor_href,
        runtime.image_display_width,
        syntax_style=runtime.syntax_style,
        code_tokens=runtime.code_tokens,
    )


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


def _story_text_block_key(block: Any) -> str:
    if isinstance(block, dict):
        return json.dumps(block, sort_keys=True)
    return str(block)


def _story_html(body: str, runtime: LimelightRuntime) -> str:
    spacing = runtime.story_spacing
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<script>
window.MathJax = {{
  tex: {{
    inlineMath: [['\\\\(', '\\\\)']],
    displayMath: [['\\\\[', '\\\\]']],
    processEscapes: true,
    // A labelled token (story_syntax) is styled before it gets here; one that is not is set plain.
    macros: {{ llrole: ['{{#2}}', 2] }}
  }},
  loader: {{ paths: {{ fonts: '{MATHJAX_FONTS}' }} }},
  output: {{ font: '{MATHS_FONTS[runtime.typography.maths_font].mathjax}' }},
  svg: {{ fontCache: 'global' }}
}};
</script>
<script defer src="{MATHJAX_SCRIPT}"></script>
<style>
html {{
  color-scheme: light;
}}
{story_typography_css(runtime.typography, runtime.fonts)}
body {{
  box-sizing: border-box;
  display: flow-root;
  margin: 0;
  padding: 0;
  color: #202124;
  background: #ffffff;
}}
code {{
  background: #f3f4f6;
  border-radius: 4px;
  padding: 0.1rem 0.25rem;
}}
pre {{
  background: #f3f4f6;
  border-radius: 6px;
  padding: 0.75rem;
  overflow-x: auto;
}}
.math-display {{
  overflow-x: auto;
}}
{STORY_IMAGE_CSS}
{STORY_FIGURE_CSS}
span.limelight-missing-image {{
  color: #b3261e;
  font-style: italic;
}}
{story_rhythm_css(spacing)}
{story_run_edge_css(spacing)}
</style>
</head>
<body>
{body}
</body>
</html>"""


@dataclass(frozen=True)
class StoryMarkdownRenderResult:
    request_id: int
    blocks_key: tuple[str, ...]
    html_body: str
    plain_text: str
    block_count: int
    char_count: int
    has_content: bool
    error: str | None = None


class StoryMarkdownRenderSignals(QObject):
    finished = Signal(object)


class StoryMarkdownRenderTask(QRunnable):
    def __init__(
        self,
        *,
        request_id: int,
        blocks: Sequence[Any],
        blocks_key: tuple[str, ...],
        render_markdown: bool,
        timing: TimingProbe,
        runtime: LimelightRuntime,
    ) -> None:
        super().__init__()
        self.request_id = request_id
        self.blocks = list(blocks)
        self.blocks_key = blocks_key
        self.render_markdown = render_markdown
        self.timing = timing
        self.runtime = runtime
        self.signals = StoryMarkdownRenderSignals()

    def run(self) -> None:
        try:
            result = _render_story_markdown_payload(
                request_id=self.request_id,
                blocks=self.blocks,
                blocks_key=self.blocks_key,
                render_markdown=self.render_markdown,
                timing=self.timing,
                runtime=self.runtime,
            )
        except Exception as error:
            logger.exception("Story markdown render worker failed")
            result = StoryMarkdownRenderResult(
                request_id=self.request_id,
                blocks_key=self.blocks_key,
                html_body=_plain_text_html(f"Could not render story text: {error}"),
                plain_text=f"Could not render story text: {error}",
                block_count=len(self.blocks),
                char_count=0,
                has_content=True,
                error=str(error),
            )
        try:
            self.signals.finished.emit(result)
        except RuntimeError:
            # The panel this was rendering for went away while it ran, which
            # happens when the story is rebuilt or the window closes mid-render.
            logger.debug("Render finished after its panel went away")


def _render_story_markdown_payload(
    *,
    request_id: int,
    blocks: Sequence[Any],
    blocks_key: tuple[str, ...],
    render_markdown: bool,
    timing: TimingProbe,
    runtime: LimelightRuntime,
) -> StoryMarkdownRenderResult:
    start_time = timing.start()
    html_blocks: list[str] = []
    plain_blocks: list[str] = []
    renderer: StoryMarkdownRenderer | None = None

    for block in blocks:
        if isinstance(block, str):
            html_blocks.append(_plain_text_html(block))
            plain_blocks.append(block)
            continue

        if isinstance(block, dict) and block.get("markdown"):
            markdown = str(block["markdown"])
            if render_markdown:
                if renderer is None:
                    renderer = story_markdown_renderer(runtime, intercept_anchors=True)
                markdown_start_time = timing.start()
                html_blocks.append(renderer.render(markdown))
                timing.log(
                    "story.markdown.render",
                    markdown_start_time,
                    [("chars", len(markdown))],
                )
            else:
                html_blocks.append(_plain_text_html(markdown))
            plain_blocks.append(markdown)

    char_count = sum(len(item) for item in plain_blocks)
    timing.log(
        "story.markdown.compile",
        start_time,
        [
            ("blocks", len(blocks)),
            ("chars", char_count),
        ],
    )
    return StoryMarkdownRenderResult(
        request_id=request_id,
        blocks_key=blocks_key,
        html_body="\n".join(html_blocks),
        plain_text="\n\n".join(plain_blocks),
        block_count=len(blocks),
        char_count=char_count,
        has_content=bool(html_blocks),
    )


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
        figure_view_index: int | None,
        figure_view_actions: Sequence[dict[str, Any]],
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
        self.figure_view_index = figure_view_index
        self.figure_view_actions = tuple(figure_view_actions)
        self.parameter_values = dict(parameter_values)
        self.width = width
        self.height = height
        self.layout_dpi = layout_dpi
        self.signals = StaticFigureViewRenderSignals()

    def run(self) -> None:
        render_start = self.runtime.timing.start()
        try:
            png_bytes = _render_static_figure_view_png_bytes(
                self.runtime,
                self.figure_id,
                figure_view_index=self.figure_view_index,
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


def _parameter_signature(runtime: LimelightRuntime) -> tuple[tuple[str, str], ...]:
    # Debug mode draws extra onto the figure, so a cached render is only good
    # for the mode it was made in; it rides along in the signature.
    return tuple(
        sorted(
            (str(parameter_id), str(value))
            for parameter_id, value in runtime.control_parameter_values.items()
        )
    ) + ((" debug", str(runtime.debug_ui)),)


def _static_figure_view_key(
    figure_id: str,
    *,
    figure_view_index: int | None = None,
    figure_view_actions: Sequence[dict[str, Any]],
    parameter_signature: tuple[tuple[str, str], ...],
    width: int,
    height: int,
    layout_dpi: float,
) -> StaticFigureViewKey:
    return (
        figure_id,
        figure_view_index,
        _figure_view_actions_signature(figure_view_actions),
        parameter_signature,
        width,
        height,
        layout_dpi,
    )


def _figure_view_actions_signature(actions: Sequence[dict[str, Any]]) -> str:
    return json.dumps(list(actions), sort_keys=True, separators=(",", ":"))


@dataclass
class _HoverPoint:
    axes: Any
    label: str
    x: Any
    y: Any
    x_categories: CategoryAxis | None
    y_categories: CategoryAxis | None
    # "day": a date; "utc": a UTC instant (the axis is in matplotlib date
    # numbers either way); None: a plain number.
    x_time: str | None


_HOVER_PIXEL_THRESHOLD_SQ = 15.0**2


def _format_hover_x(x_value: float, x_categories: CategoryAxis | None, x_time: str | None) -> str:
    category = x_categories.label(x_value) if x_categories is not None else None
    if category is not None:
        return category
    if x_time == "day":
        return mdates.num2date(x_value).strftime("%Y-%m-%d")
    if x_time == "utc":
        return mdates.num2date(x_value).strftime("%Y-%m-%d %H:%M:%S UTC")
    return f"{x_value:.4g}"


def _static_figure_view(
    runtime: LimelightRuntime,
    figure_id: str,
    *,
    figure_view_index: int | None,
    figure_view_actions: Sequence[dict[str, Any]],
    parameter_values: dict[str, Any] | None,
    width: int,
    height: int,
    layout_dpi: float,
) -> MatplotlibFigure:
    """One figure view drawn on a figure of its own, ``width`` by ``height`` pixels at ``layout_dpi``."""

    _configure_figure_typography()
    # The PDF renders without the app having registered the document's fonts.
    register_fonts_with_matplotlib(runtime.fonts, runtime.typography)
    figure = MatplotlibFigure(
        figsize=(max(width, 1) / layout_dpi, max(height, 1) / layout_dpi),
        dpi=layout_dpi,
        constrained_layout=True,
    )
    FigureCanvasAgg(figure)
    _render_figure_view_to_matplotlib_figure(
        runtime,
        figure,
        figure_id,
        figure_view_index=figure_view_index,
        figure_view_actions=figure_view_actions,
        parameter_values=parameter_values,
    )
    return figure


def _render_static_figure_view_png_bytes(
    runtime: LimelightRuntime,
    figure_id: str,
    *,
    figure_view_index: int | None = None,
    figure_view_actions: Sequence[dict[str, Any]] = (),
    parameter_values: dict[str, Any] | None = None,
    width: int,
    height: int,
    layout_dpi: float = CSS_PIXELS_PER_INCH,
    dpi: int | None = None,
) -> bytes:
    """Draw one figure view, ``width`` by ``height`` pixels, to PNG.

    ``layout_dpi`` is what a point comes out as: at CSS_PIXELS_PER_INCH the
    labels are the story's text size, and a zoomed story passes a zoomed
    resolution so its figures zoom with it, the same figure seen closer. A
    higher output ``dpi`` only adds pixels.
    """

    start_time = runtime.timing.start()
    output_dpi = layout_dpi if dpi is None else dpi
    figure = _static_figure_view(
        runtime,
        figure_id,
        figure_view_index=figure_view_index,
        figure_view_actions=figure_view_actions,
        parameter_values=parameter_values,
        width=width,
        height=height,
        layout_dpi=layout_dpi,
    )

    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=output_dpi)
    runtime.timing.log(
        "story.static_figure_view.render",
        start_time,
        [
            ("figure", figure_id),
            ("width", width),
            ("height", height),
            ("dpi", output_dpi),
        ],
    )
    return buffer.getvalue()


def _render_static_figure_view_pdf(
    runtime: LimelightRuntime,
    figure_id: str,
    output_path: Path,
    *,
    figure_view_index: int | None = None,
    figure_view_actions: Sequence[dict[str, Any]] = (),
    parameter_values: dict[str, Any] | None = None,
    width: int,
    height: int,
    layout_dpi: float = CSS_PIXELS_PER_INCH,
    rasterize_above_points: int | None = None,
    raster_dpi: int = 300,
) -> Path:
    """Draw one figure view, ``width`` by ``height`` pixels at ``layout_dpi``, to a PDF.

    The PDF is the figure at its printed size, vector, with its fonts
    embedded in it, so the story's PDF can place it as it is. An artist with
    more than ``rasterize_above_points`` points is drawn as an image at
    ``raster_dpi`` instead; everything around it stays vector.
    """

    start_time = runtime.timing.start()
    figure = _static_figure_view(
        runtime,
        figure_id,
        figure_view_index=figure_view_index,
        figure_view_actions=figure_view_actions,
        parameter_values=parameter_values,
        width=width,
        height=height,
        layout_dpi=layout_dpi,
    )
    rasterized = rasterize_large_artists(figure, rasterize_above_points)
    # TrueType rather than matplotlib's default Type 3, so the text in a
    # figure is text a reader can select and search. The dpi reaches only
    # what was rasterised.
    with matplotlib.rc_context({"pdf.fonttype": 42}):
        figure.savefig(output_path, format="pdf", dpi=raster_dpi)
    runtime.timing.log(
        "story.static_figure_view.render_pdf",
        start_time,
        [
            ("figure", figure_id),
            ("width", width),
            ("height", height),
            ("rasterized", rasterized),
        ],
    )
    return output_path


def _render_figure_view_to_matplotlib_figure(
    runtime: LimelightRuntime,
    figure: MatplotlibFigure,
    figure_id: str | None,
    *,
    figure_view_index: int | None = None,
    figure_view_actions: Sequence[dict[str, Any]] = (),
    parameter_values: dict[str, Any] | None = None,
    zoom_syncs: list[Any] | None = None,
    hover_sink: list[_HoverPoint] | None = None,
) -> None:
    figure.clear()
    # matplotlib holds an xlim callback by a weak reference, so a large
    # series' ZoomSync must be kept alive or it stops following the axes - in
    # particular a window set on a linked panel once every panel is drawn.
    # The caller keeps them past this call when it wants them (the app, to
    # pan and zoom); a static drawing keeps them for the drawing.
    if zoom_syncs is None:
        zoom_syncs = []

    text = runtime.figure_text()
    if figure_id is None:
        axes = figure.add_subplot(111)
        axes.text(0.5, 0.5, "No figure selected", ha="center", va="center", fontproperties=text.body)
        axes.set_axis_off()
        return

    figure_spec = runtime.figure_specs.get(figure_id)
    if figure_spec is None:
        axes = figure.add_subplot(111)
        axes.text(0.5, 0.5, f"Unknown figure: {figure_id}", ha="center", va="center", fontproperties=text.body)
        axes.set_axis_off()
        return

    if figure_spec["mapSpecs"]:
        axes = figure.add_subplot(111)
        _draw_map_contents(runtime, axes, figure_id, figure_spec["mapSpecs"][0], figure_view_index=figure_view_index)
        return

    axes_specs = figure_spec["axesSpecs"]
    if not axes_specs:
        raise TypeError(f"FigureSpec {figure_id!r} has no axesSpecs")
    panels = _add_panels(figure, axes_specs)
    _share_x_axes(panels, axes_specs)
    _share_y_axes(panels, axes_specs)
    labels_x = _panels_labelling_x(panels, axes_specs)
    # Panels sharing an x-axis share its tick labels, so they share its
    # categories too: a category has one place whichever panel draws it.
    x_categories_by_group: dict[Any, CategoryAxis | None] = {}
    for axes_spec in axes_specs:
        group = _x_share_group(axes_spec)
        if group not in x_categories_by_group:
            x_categories_by_group[group] = CategoryAxis.for_axis(axes_spec["xAxis"])

    for index, (axes, axes_spec) in enumerate(zip(panels, axes_specs)):
        _draw_plot_contents(
            runtime,
            axes,
            figure_id,
            axes_spec,
            figure_view_index=figure_view_index,
            figure_view_actions=_actions_for_axes(figure_view_actions, axes_spec["id"]),
            parameter_values=parameter_values,
            zoom_syncs=zoom_syncs,
            show_title=index == 0,
            show_x_axis=index in labels_x,
            hover_sink=hover_sink,
            x_categories=x_categories_by_group[_x_share_group(axes_spec)],
        )
    _reapply_x_windows(panels, axes_specs, figure_view_actions)
    # Stacked panels' y labels sit at one x whatever width their tick labels
    # take, so the column reads as one. A placed panel is where its frame put it.
    figure.align_ylabels([axes for axes in panels if axes.get_subplotspec() is not None])


def _reapply_x_windows(
    panels: Sequence[Any], axes_specs: Sequence[dict[str, Any]], figure_view_actions: Sequence[dict[str, Any]]
) -> None:
    """Sets each panel's x window again, once every panel is drawn.

    A large series opens on the whole range of every series on its shared
    x-axis, so a panel drawn after the one a window was set on would undo
    it. Setting it again last makes it the window of the linked panels,
    and the series redraw for it.
    """
    for axes, axes_spec in zip(panels, axes_specs):
        actions = _combined_axes_actions(axes_spec, _actions_for_axes(figure_view_actions, axes_spec["id"]))
        x_window, _ = _axes_action_windows(actions, axes_spec["xAxis"], axes_spec["yAxis"])
        if x_window is not None:
            axes.set_xlim(*_plot_window(x_window, axes_spec["xAxis"]))


def _add_panels(figure: MatplotlibFigure, axes_specs: Sequence[dict[str, Any]]) -> list[Any]:
    """One Axes per axesSpec, placed as the spec asks.

    Panels without a `frame` are stacked top to bottom, each `heightRatio`
    tall relative to the others, and the figure's layout engine fits their
    margins to their labels. A panel with a `frame` is placed exactly there,
    as matplotlib's `add_axes` does, and the layout engine leaves it alone;
    when every panel is placed that way there is nothing for it to do.
    """
    panels: list[Any] = [None] * len(axes_specs)
    stacked = [index for index, spec in enumerate(axes_specs) if spec.get("frame") is None]
    if stacked:
        ratios = [float(axes_specs[index].get("heightRatio") or 1.0) for index in stacked]
        grid = figure.add_gridspec(len(stacked), 1, height_ratios=ratios)
        for row, index in enumerate(stacked):
            panels[index] = figure.add_subplot(grid[row, 0])
    else:
        figure.set_layout_engine("none")
    for index, spec in enumerate(axes_specs):
        frame = spec.get("frame")
        if frame is not None:
            panels[index] = figure.add_axes((frame["left"], frame["bottom"], frame["width"], frame["height"]))
    return panels


def _panels_labelling_x(panels: Sequence[Any], axes_specs: Sequence[dict[str, Any]]) -> set[int]:
    """Which panels label their x-axis: those with no panel of their share group below them.

    Panels sharing an x-axis read as one column, so only the lowest labels
    it; a panel sharing with nothing labels its own.
    """
    bottoms = [axes.get_position().y0 for axes in panels]
    groups = [_x_share_group(spec) for spec in axes_specs]
    labelling: set[int] = set()
    for index, group in enumerate(groups):
        siblings = [other for other in range(len(panels)) if other != index and groups[other] == group]
        # Ungrouped panels are still linked together by _share_x_axes.
        if not any(bottoms[other] < bottoms[index] - 1e-9 for other in siblings):
            labelling.add(index)
    return labelling


def _x_share_group(axes_spec: dict[str, Any]) -> Any:
    """The group of panels whose x-axes are linked: the xAxis's shareGroup.

    Panels with no shareGroup are linked to each other, except that a
    discrete x-axis links only with one of the same categories: linked
    panels share their tick labels, which would otherwise name one panel's
    categories under another's points.
    """
    x_axis = axes_spec["xAxis"]
    group = x_axis.get("shareGroup")
    if group is None and axis_data_type_kind(x_axis) == "discrete":
        return ("discrete", axis_data_type_signature(x_axis))
    return group


def _share_x_axes(panels: Sequence[Any], axes_specs: Sequence[dict[str, Any]]) -> None:
    """Links the x-axes of panels whose xAxis specs name the same shareGroup.

    Panels with no shareGroup are still linked to each other: a stack of
    panels reads as one figure, and a package written before shareGroup was
    honoured expects to pan and zoom them together. See _x_share_group.
    """
    leaders: dict[Any, Any] = {}
    for axes, axes_spec in zip(panels, axes_specs):
        group = _x_share_group(axes_spec)
        leader = leaders.get(group)
        if leader is None:
            leaders[group] = axes
        else:
            axes.sharex(leader)


def _share_y_axes(panels: Sequence[Any], axes_specs: Sequence[dict[str, Any]]) -> None:
    """Links the y-axes of panels whose yAxis specs name the same shareGroup.

    Unlike x, a y-axis with no shareGroup is linked to nothing: stacked
    panels usually plot different quantities, each on its own scale.
    """
    leaders: dict[Any, Any] = {}
    for axes, axes_spec in zip(panels, axes_specs):
        group = axes_spec["yAxis"].get("shareGroup")
        if group is None:
            continue
        leader = leaders.get(group)
        if leader is None:
            leaders[group] = axes
        else:
            axes.sharey(leader)


def _add_colorbar(axes: Any, mappable: Any) -> Any:
    """A colour bar to the right of `axes`.

    A stacked panel gives up some of its width for it, as matplotlib's
    `figure.colorbar(ax=...)` does. A panel placed by `frame` keeps its frame
    - the frame is where the author put the plot - and the bar goes just
    outside it, where `figure.colorbar` would have put it had the frame been
    the part of the panel left after the bar took its share; unless that is
    off the figure, when the bar takes its share of the frame after all.
    """
    if axes.get_subplotspec() is not None:
        return axes.figure.colorbar(mappable, ax=axes)
    # matplotlib's defaults: the bar's slot is `fraction` of the original
    # width, after a `pad` gap, and the plot keeps the rest.
    fraction, pad, aspect = 0.15, 0.05, 20
    left, bottom, width, height = axes.get_position().bounds
    original_width = width / (1.0 - fraction - pad)
    if left + original_width > 1.0:
        # No room beside a frame that reaches the figure's edge: the bar
        # takes its share of the frame instead.
        return axes.figure.colorbar(mappable, ax=axes)
    cax = axes.figure.add_axes((left + width + pad * original_width, bottom, fraction * original_width, height))
    cax.set_box_aspect(aspect)
    cax.set_anchor((0.0, 0.5))
    return axes.figure.colorbar(mappable, cax=cax)


def _draw_scatter_artist(
    axes: Any,
    artist: dict[str, Any],
    series: Any,
    x_values: list[float],
    y_values: list[float],
    alpha: float | None,
    label: str,
    line_colors: dict[str, str],
    y_name: str,
    text: FigureText,
) -> None:
    marker = artist.get("marker") or "o"
    alpha_value = 1.0 if alpha is None else alpha
    default_size = _to_float(artist.get("size")) or 24.0
    edge_color = artist.get("edgeColor")
    edge_color = panel_render.DEFAULT_SCATTER_EDGE_COLOR if edge_color is None else edge_color
    edge_width = _to_float(artist.get("edgeWidth"))
    edge_width = panel_render.DEFAULT_SCATTER_EDGE_WIDTH if edge_width is None else edge_width
    collection = None
    if series.color_kind == "continuous":
        collection = axes.scatter(
            x_values,
            y_values,
            label=label,
            s=series.sizes or default_size,
            c=series.colors,
            cmap="viridis",
            marker=marker,
            edgecolors=edge_color,
            linewidths=edge_width,
            alpha=alpha_value,
            zorder=3,
        )
        if artist.get("colorbar") is not False:
            colorbar = _add_colorbar(axes, collection)
            colorbar.set_label(series.color_label, fontproperties=text.axis_label, labelpad=text.axis_label_pad_pt)
            text.style_ticks(colorbar.ax)
    elif series.color_kind == "categorical":
        palette = matplotlib.colormaps["tab10"].colors
        categories: list[str] = []
        seen: set[str] = set()
        for value in series.colors:
            if value not in seen:
                seen.add(value)
                categories.append(value)
        for category_index, category in enumerate(categories):
            indices = [index for index, value in enumerate(series.colors) if value == category]
            axes.scatter(
                [x_values[index] for index in indices],
                [y_values[index] for index in indices],
                label=str(category),
                s=[series.sizes[index] for index in indices] if series.sizes else default_size,
                color=palette[category_index % len(palette)],
                marker=marker,
                edgecolors=edge_color,
                linewidths=edge_width,
                alpha=alpha_value,
                zorder=3,
            )
    else:
        color = artist.get("color") or line_colors.get(y_name)
        collection = axes.scatter(
            x_values,
            y_values,
            label=label,
            s=series.sizes or default_size,
            color=color,
            marker=marker,
            edgecolors=edge_color,
            linewidths=edge_width,
            alpha=alpha_value,
            zorder=3,
        )
    if collection is not None and artist.get("sizeBy") is not None:
        handles, size_labels = collection.legend_elements(prop="sizes", num=4)
        size_legend = text.add_legend(axes, handles, size_labels, title=series.size_label, loc="lower right")
        axes.add_artist(size_legend)


def _draw_plot_contents(
    runtime: LimelightRuntime,
    axes: Any,
    figure_id: str,
    axes_spec: dict[str, Any],
    *,
    figure_view_index: int | None = None,
    figure_view_actions: Sequence[dict[str, Any]],
    parameter_values: dict[str, Any] | None = None,
    zoom_syncs: list[Any] | None = None,
    show_title: bool = True,
    show_x_axis: bool = True,
    hover_sink: list[_HoverPoint] | None = None,
    x_categories: CategoryAxis | None = None,
) -> tuple[list[Any], list[str]]:
    """Draws one panel. `x_categories` is the discrete x-axis's categories
    when the panel shares them with others; left out, a discrete x-axis
    gets its own."""
    active_parameter_values = runtime.control_parameter_values if parameter_values is None else parameter_values
    text = runtime.figure_text()
    x_axis_binding = axes_spec["xAxis"]
    y_axis_binding = axes_spec["yAxis"]
    if axis_scale(x_axis_binding) == "Log":
        axes.set_xscale("log")
        _label_log_axis(axes.xaxis)
    if axis_scale(y_axis_binding) == "Log":
        axes.set_yscale("log")
        _label_log_axis(axes.yaxis)
    axes_actions = _combined_axes_actions(axes_spec, figure_view_actions)
    x_window, y_window = _axes_action_windows(axes_actions, x_axis_binding, y_axis_binding)
    has_data = False
    line_colors: dict[str, str] = {}
    # Shared by the axes' artists, so each category has one place on a discrete axis:
    if x_categories is None:
        x_categories = CategoryAxis.for_axis(x_axis_binding)
    y_categories = CategoryAxis.for_axis(y_axis_binding)
    visible_artists = [
        artist
        for action in axes_actions
        if (artist := _axes_action_plot_artist(action)) is not None and _artist_visible(artist, active_parameter_values)
    ]
    # Every artist's points before any is drawn, so a value outside a
    # discrete axis's categories leaves the panel saying so, not half drawn:
    try:
        all_series = [
            None if _is_timeseries_artist(artist) else runtime.plot_series(artist, x_categories=x_categories, y_categories=y_categories)
            for artist in visible_artists
        ]
    except CategoryError as error:
        logger.warning("Figure %r panel %r not drawn: %s", figure_id, axes_spec["id"], error)
        axes.text(0.5, 0.5, str(error), ha="center", va="center", wrap=True, fontproperties=text.body)
        axes.set_axis_off()
        return [], []
    for artist, series in zip(visible_artists, all_series):
        if series is None:
            artist_start_time = runtime.timing.start()
            try:
                zoom_sync = _install_timeseries_artist(runtime, axes, artist)
            except RemoteFileNotDownloaded as error:
                logger.warning("Figure %r panel %r not drawn: %s", figure_id, axes_spec["id"], error)
                axes.text(0.5, 0.5, str(error), ha="center", va="center", wrap=True, fontproperties=text.body)
                axes.set_axis_off()
                return [], []
            if zoom_sync is not None:
                if zoom_syncs is not None:
                    zoom_syncs.append(zoom_sync)
                runtime.timing.log(
                    "plot.envelope.build",
                    artist_start_time,
                    [
                        ("figure", figure_id),
                        ("artist", artist.get("id") or artist["y"]),
                        ("kind", "timeSeries"),
                    ],
                )
                has_data = True
            continue
        if not series.points:
            continue
        artist_start_time = runtime.timing.start()
        x_values = _plot_x_values([x for x, _ in series.points], x_axis_binding)
        y_values = [y for _, y in series.points]
        alpha = _to_float(artist.get("alpha"))
        y_name = artist.get("y") or ""
        if _is_scatter_artist(artist):
            label = artist.get("label") or "_nolegend_"
            _draw_scatter_artist(axes, artist, series, x_values, y_values, alpha, label, line_colors, y_name, text)
            artist_kind = "scatter"
            hover_label = label
        elif _is_stem_artist(artist):
            label = artist.get("label") or "_nolegend_"
            baseline = _to_float(artist.get("baseline")) or 0.0
            markerline, stemlines, baseline_artist = axes.stem(
                x_values,
                y_values,
                bottom=baseline,
                basefmt=" ",
            )
            markerline.set_label(label)
            markerline.set_alpha(1.0 if alpha is None else alpha)
            stemlines.set_alpha(1.0 if alpha is None else alpha)
            stem_color = artist.get("color")
            if stem_color:
                markerline.set_color(stem_color)
                stemlines.set_color(stem_color)
            artist_kind = "stem"
            hover_label = label
        else:
            line = panel_render.draw_line(
                axes,
                x_values,
                y_values,
                label=series.label,
                color=artist.get("color"),
                linestyle=artist.get("linestyle"),
                linewidth=_to_float(artist.get("linewidth")),
                draw_style=artist.get("drawStyle"),
                marker=artist.get("marker"),
                alpha=alpha,
                fill_color=artist.get("fillColor"),
                fill_alpha=_to_float(artist.get("fillAlpha")),
                fill_baseline=_to_float(artist.get("fillBaseline")) or 0.0,
            )
            line_colors[y_name] = line.get_color()
            if artist.get("missingMarker") != "none":
                # The same red cross the large-series view draws at a missing
                # sample, at the height of the last good one.
                from lightspeed.mpl import add_missing_marks
                from lightspeed.view import missing_sample_marks

                mx, my = missing_sample_marks(
                    np.asarray(x_values, dtype=float), np.array([np.nan if y is None else y for y in y_values], dtype=float)
                )
                if mx.size:
                    add_missing_marks(axes).set_data(mx, my)
            artist_kind = "line"
            hover_label = series.label
        if hover_sink is not None:
            hover_sink.append(
                _HoverPoint(
                    axes=axes,
                    label=hover_label,
                    x=np.asarray(x_values, dtype=float),
                    y=np.asarray(y_values, dtype=float),
                    x_categories=x_categories,
                    y_categories=y_categories,
                    x_time=_hover_x_time(x_axis_binding),
                )
            )
        runtime.timing.log(
            "plot.artist.build",
            artist_start_time,
            [
                ("figure", figure_id),
                ("artist", artist.get("id") or y_name),
                ("kind", artist_kind),
                ("points", len(series.points)),
            ],
        )
        has_data = True

    if not has_data:
        axes.text(0.5, 0.5, "No plottable data", ha="center", va="center", fontproperties=text.body)
        axes.set_axis_off()
        return [], []

    # Every category gets a tick, a declared one too when nothing draws it,
    # and half a row's margin beyond the first and last. Panels sharing the
    # x-axis share its ticks, so the last panel drawn labels every category
    # its siblings numbered. The margin is data, not a limit, so an x window
    # set on any of the linked panels still wins:
    if x_categories is not None and x_categories.categories:
        # Not set_xticks, which would widen the view to every tick:
        axes.xaxis.set_major_locator(FixedLocator(range(len(x_categories.categories))))
        axes.xaxis.set_major_formatter(FixedFormatter(x_categories.categories))
        axes.update_datalim([(-0.5, 0.0), (len(x_categories.categories) - 0.5, 0.0)], updatey=False)
        axes.set_xmargin(0)
    if y_categories is not None and y_categories.categories:
        axes.set_yticks(range(len(y_categories.categories)), y_categories.categories)
        axes.set_ylim(-0.5, len(y_categories.categories) - 0.5)

    # Set on whichever panel it was given for: panels sharing the x-axis share
    # its limits, so it is the window of them all, not just of the panel that
    # labels the axis (fig.view().xlim() aims at the top one by default).
    if x_window is not None:
        axes.set_xlim(*_plot_window(x_window, x_axis_binding))
    if y_window is not None:
        axes.set_ylim(*y_window)

    _apply_axes_action_decorators(axes, axes_spec, axes_actions, text)
    text.set_ylabel(axes, axis_label(y_axis_binding))
    axes.grid(True, color="#dddddd", linewidth=0.8)
    text.style_ticks(axes)
    # A panel titles itself when it says so; otherwise the figure's title
    # sits over the first panel, which is the whole title of a one-plot figure.
    panel_title = axes_spec.get("title")
    if panel_title:
        text.set_title(axes, panel_title)
    elif show_title:
        text.set_title(axes, runtime.figure_specs[figure_id]["title"])
    if show_x_axis:
        text.set_xlabel(axes, axis_label(x_axis_binding))
        _format_axis(axes, x_axis_binding, "x")
    else:
        axes.tick_params(axis="x", labelbottom=False)
    handles, labels = _legend_entries(axes)
    if handles and axes_spec.get("legend") is not False:
        text.add_legend(axes, handles, labels, loc="best")
    return list(handles), list(labels)


def _legend_entries(axes: Any) -> tuple[list[Any], list[str]]:
    """The axes' legend entries, each kind of missing sample named once however many series hold it."""
    from lightspeed.mpl import MISSING_GID

    handles, labels = axes.get_legend_handles_labels()
    kept_handles: list[Any] = []
    kept_labels: list[str] = []
    seen_missing: set[str] = set()
    for handle, label in zip(handles, labels):
        if getattr(handle, "get_gid", lambda: None)() == MISSING_GID:
            if label in seen_missing:
                continue
            seen_missing.add(label)
        kept_handles.append(handle)
        kept_labels.append(label)
    return kept_handles, kept_labels


def _draw_map_contents(
    runtime: LimelightRuntime,
    axes: Any,
    figure_id: str,
    map_spec: dict[str, Any],
    *,
    figure_view_index: int | None = None,
) -> None:
    has_data = False
    text = runtime.figure_text()
    longitude_window, latitude_window = _map_action_windows(map_spec["actions"])
    for action in map_spec["actions"]:
        geojson_layer = _map_action_geojson_layer(action)
        if geojson_layer is not None:
            _draw_geojson_layer(runtime, axes, geojson_layer)
            has_data = True
            continue
        scatter = _map_action_dataset_scatter(action)
        if scatter is not None:
            map_series = _map_scatter_points(runtime, scatter)
            if not map_series.points:
                continue
            _draw_map_scatter(axes, scatter, map_series, text)
            has_data = True

    if not has_data:
        axes.text(0.5, 0.5, "No plottable map data", ha="center", va="center", fontproperties=text.body)
        axes.set_axis_off()
        return

    if longitude_window is not None:
        axes.set_xlim(*longitude_window)
    if latitude_window is not None:
        axes.set_ylim(*latitude_window)
    text.set_title(axes, runtime.figure_specs[figure_id]["title"])
    text.set_xlabel(axes, "Longitude")
    text.set_ylabel(axes, "Latitude")
    text.style_ticks(axes)
    axes.set_aspect("equal", adjustable="box")
    axes.grid(True, color="#dddddd", linewidth=0.6)
    text.add_legend(axes, loc="best")


def _map_action_windows(actions: Sequence[dict[str, Any]]) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
    longitude_window = None
    latitude_window = None
    for action in actions:
        limits = action.get("MapActionSetLimits")
        if limits is None and "longitudeLower" in action:
            limits = action
        if limits is None:
            continue
        longitude_window = (float(limits["longitudeLower"]), float(limits["longitudeUpper"]))
        latitude_window = (float(limits["latitudeLower"]), float(limits["latitudeUpper"]))
    return longitude_window, latitude_window


def _map_action_geojson_layer(action: dict[str, Any]) -> dict[str, Any] | None:
    layer = action.get("MapActionAddGeoJsonLayer")
    if layer is not None:
        return layer
    if "path" in action:
        return action
    return None


def _map_action_dataset_scatter(action: dict[str, Any]) -> dict[str, Any] | None:
    scatter = action.get("MapActionAddDatasetScatter")
    if scatter is not None:
        return scatter
    if "longitude" in action and "latitude" in action:
        return action
    return None


def _draw_map_scatter(axes: Any, scatter: dict[str, Any], series: "MapScatterSeries", text: FigureText) -> None:
    longitudes = [longitude for longitude, _ in series.points]
    latitudes = [latitude for _, latitude in series.points]
    label = scatter.get("label") or "_nolegend_"
    if series.color_kind == "continuous":
        collection = axes.scatter(
            longitudes,
            latitudes,
            label=label,
            s=series.sizes or 32.0,
            c=series.colors,
            cmap="viridis",
            edgecolors="white",
            linewidths=0.5,
            zorder=4,
        )
        colorbar = axes.figure.colorbar(collection, ax=axes)
        colorbar.set_label(series.color_label, fontproperties=text.axis_label, labelpad=text.axis_label_pad_pt)
        text.style_ticks(colorbar.ax)
    elif series.color_kind == "categorical":
        palette = matplotlib.colormaps["tab10"].colors
        categories: list[str] = []
        seen: set[str] = set()
        for value in series.colors:
            if value not in seen:
                seen.add(value)
                categories.append(value)
        for category_index, category in enumerate(categories):
            indices = [index for index, value in enumerate(series.colors) if value == category]
            axes.scatter(
                [longitudes[index] for index in indices],
                [latitudes[index] for index in indices],
                label=str(category),
                s=[series.sizes[index] for index in indices] if series.sizes else 32.0,
                color=palette[category_index % len(palette)],
                edgecolors="white",
                linewidths=0.5,
                zorder=4,
            )
    else:
        axes.scatter(
            longitudes,
            latitudes,
            label=label,
            s=series.sizes or 32.0,
            edgecolors="white",
            linewidths=0.5,
            zorder=4,
        )


def _draw_geojson_layer(runtime: LimelightRuntime, axes: Any, layer: dict[str, Any]) -> None:
    geojson = json.loads(runtime.package.read_text(layer["path"]))
    patches = []
    for ring in _geojson_polygon_rings(geojson):
        if len(ring) >= 3:
            patches.append(Polygon(ring, closed=True))
    if not patches:
        return
    collection = PatchCollection(
        patches,
        facecolor=layer.get("fill") or "#eeeeee",
        edgecolor=layer.get("stroke") or "#888888",
        linewidths=0.7,
        alpha=_to_float(layer.get("alpha")) if layer.get("alpha") is not None else 0.75,
        zorder=1,
        label=layer.get("label") or "_nolegend_",
    )
    axes.add_collection(collection)
    axes.autoscale_view()


def _geojson_polygon_rings(geojson: dict[str, Any]) -> list[list[tuple[float, float]]]:
    rings: list[list[tuple[float, float]]] = []
    geojson_type = geojson["type"]
    if geojson_type == "FeatureCollection":
        for feature in geojson["features"]:
            rings.extend(_geojson_polygon_rings(feature["geometry"]))
        return rings
    if geojson_type == "Feature":
        return _geojson_polygon_rings(geojson["geometry"])
    if geojson_type == "Polygon":
        return [_geojson_ring_to_points(ring) for ring in geojson["coordinates"][:1]]
    if geojson_type == "MultiPolygon":
        for polygon in geojson["coordinates"]:
            rings.extend(_geojson_ring_to_points(ring) for ring in polygon[:1])
        return rings
    raise TypeError(f"Unsupported GeoJSON geometry type {geojson_type!r}")


def _geojson_ring_to_points(ring: Sequence[Sequence[Any]]) -> list[tuple[float, float]]:
    points = []
    for coordinate in ring:
        if len(coordinate) < 2:
            continue
        longitude = _to_float(coordinate[0])
        latitude = _to_float(coordinate[1])
        if longitude is not None and latitude is not None:
            points.append((longitude, latitude))
    return points


@dataclass(frozen=True)
class MapScatterSeries:
    points: list[tuple[float, float]]
    sizes: list[float] | None = None
    colors: list[Any] | None = None
    color_kind: str | None = None
    color_label: str | None = None


def _map_scatter_points(runtime: LimelightRuntime, scatter: dict[str, Any]) -> MapScatterSeries:
    longitude_table, longitude_column = refs.parse_column_ref(scatter["longitude"])
    latitude_table, latitude_column = refs.parse_column_ref(scatter["latitude"])
    longitude_rows = runtime.rows_for_source(longitude_table)
    latitude_rows = (
        longitude_rows if latitude_table == longitude_table else runtime.rows_for_source(latitude_table)
    )

    size_ref = scatter.get("sizeBy")
    size_values: list[float | None] | None = None
    if size_ref is not None:
        size_table, size_column = refs.parse_column_ref(size_ref)
        size_rows = longitude_rows if size_table == longitude_table else runtime.rows_for_source(size_table)
        size_values = [_to_float(row.get(size_column)) for row in size_rows]

    color_ref = scatter.get("colorBy")
    color_values: list[Any] | None = None
    color_kind: str | None = None
    color_label: str | None = None
    if color_ref is not None:
        color_table, color_column = refs.parse_column_ref(color_ref)
        color_rows = longitude_rows if color_table == longitude_table else runtime.rows_for_source(color_table)
        raw_color_values = [row.get(color_column) for row in color_rows]
        color_label = color_column
        non_null = [value for value in raw_color_values if value is not None]
        if non_null and all(_to_float(value) is not None for value in non_null):
            color_kind = "continuous"
            color_values = [_to_float(value) for value in raw_color_values]
        else:
            color_kind = "categorical"
            color_values = [str(value) if value is not None else None for value in raw_color_values]

    count = min(len(longitude_rows), len(latitude_rows))
    if size_values is not None:
        count = min(count, len(size_values))
    if color_values is not None:
        count = min(count, len(color_values))

    points = []
    sizes = [] if size_values is not None else None
    colors = [] if color_values is not None else None
    for index in range(count):
        longitude = _to_float(longitude_rows[index].get(longitude_column))
        latitude = _to_float(latitude_rows[index].get(latitude_column))
        if longitude is not None and latitude is not None:
            points.append((longitude, latitude))
            if sizes is not None:
                sizes.append(size_values[index] or 32.0)
            if colors is not None:
                colors.append(color_values[index])
    return MapScatterSeries(points=points, sizes=sizes, colors=colors, color_kind=color_kind, color_label=color_label)


def _axes_action_plot_artist(action: Any) -> dict[str, Any] | None:
    add_data = action.get("AxesActionAddData")
    if add_data is not None:
        return add_data
    if "y" in action:
        return action
    return None


def _actions_for_axes(
    figure_view_actions: Sequence[dict[str, Any]],
    axes_id: Any,
) -> tuple[dict[str, Any], ...]:
    return tuple(
        action_binding["action"]
        for action_binding in figure_view_actions
        if action_binding["ref"] == axes_id
    )


def _combined_axes_actions(
    axes_spec: dict[str, Any],
    figure_view_actions: Sequence[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    base_actions = tuple(axes_spec["actions"])
    return (*base_actions, *tuple(figure_view_actions))


def _axes_action_windows(
    actions: Sequence[dict[str, Any]],
    x_axis_binding: dict[str, Any],
    y_axis_binding: dict[str, Any],
) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
    x_window = None
    y_window = None
    for action in actions:
        limit = action.get("AxesActionSetLimits")
        if limit is None and is_axis_limit_payload(action):
            limit = action
        if limit is None:
            continue
        limit_axis, window = _axis_limit_window(limit, x_axis_binding, y_axis_binding)
        if limit_axis == "x":
            x_window = window
        else:
            y_window = window
    return x_window, y_window


def _axis_limit_window(
    limit: dict[str, Any],
    x_axis_binding: dict[str, Any],
    y_axis_binding: dict[str, Any],
) -> tuple[str, tuple[float, float] | None]:
    shape = axis_limit_shape(limit)
    if shape.kind == "continuous":
        return (shape.axis, _float_limit_window(limit, shape.axis))
    axis_binding = x_axis_binding if shape.axis == "x" else y_axis_binding
    return (shape.axis, _utc_time_window(limit, axis_binding))


def _float_limit_window(limit: dict[str, Any], axis: str) -> tuple[float, float] | None:
    lower = _to_float(limit.get(f"{axis}Lower"))
    upper = _to_float(limit.get(f"{axis}Upper"))
    if lower is None or upper is None or lower == upper:
        return None
    return (min(lower, upper), max(lower, upper))


def _utc_time_window(
    limit: dict[str, Any],
    axis_binding: dict[str, Any],
) -> tuple[float, float] | None:
    axis = "x" if "xStart" in limit else "y"
    start = _time_limit_coordinate(limit.get(f"{axis}Start"), axis_binding)
    end = _time_limit_coordinate(limit.get(f"{axis}End"), axis_binding)
    if start is None or end is None or start == end:
        return None
    return (min(start, end), max(start, end))


def _axis_limit_point(
    limit: dict[str, Any],
    x_axis_binding: dict[str, Any],
    y_axis_binding: dict[str, Any],
) -> tuple[str, float] | None:
    """Like `_axis_limit_window`, but for the degenerate lower==upper case that
    `_float_limit_window`/`_utc_time_window` collapse to `None` (correct for
    `AxesActionSetLimits`, which must never set a zero-width axis range, but wrong
    for `AxesDecoratorVSpan`, which uses lower==upper to mean a single-point marker).
    """
    shape = axis_limit_shape(limit)
    axis = shape.axis
    if shape.kind == "continuous":
        lower = _to_float(limit.get(f"{axis}Lower"))
        upper = _to_float(limit.get(f"{axis}Upper"))
        if lower is not None and upper is not None and lower == upper:
            return (axis, lower)
        return None
    axis_binding = x_axis_binding if axis == "x" else y_axis_binding
    start = _time_limit_coordinate(limit.get(f"{axis}Start"), axis_binding)
    end = _time_limit_coordinate(limit.get(f"{axis}End"), axis_binding)
    if start is not None and end is not None and start == end:
        return (axis, start)
    return None


def _artist_visible(artist: dict[str, Any], parameter_values: dict[str, Any]) -> bool:
    visible_when = artist.get("visibleWhen")
    if visible_when is None:
        return True
    parameter_id = visible_when.get("controlParameter")
    expected_value = visible_when.get("value")
    if parameter_id is None:
        return True
    return parameter_values.get(parameter_id) == expected_value


def _apply_axes_action_decorators(
    axes: Any,
    axes_spec: dict[str, Any],
    axes_actions: Sequence[dict[str, Any]],
    text: FigureText,
) -> None:
    for action in axes_actions:
        decorator = action.get("AxesActionAddDecorator")
        if decorator is None and ("xLimit" in action or "yLimit" in action or "arrow" in action):
            decorator = action
        if decorator is None:
            continue
        annotation = decorator.get("AxesDecoratorAnnotation")
        if annotation is None and "arrow" in decorator:
            annotation = decorator
        if annotation is not None:
            _apply_arrow_annotation(axes, annotation, text)
            continue

        rect = decorator.get("AxesDecoratorRect")
        if rect is None and "xLimit" in decorator and "yLimit" in decorator:
            rect = decorator
        if rect is not None:
            _apply_rect_decorator(axes, axes_spec, rect, text)
            continue

        vspan = decorator.get("AxesDecoratorVSpan")
        if vspan is None and "xLimit" in decorator and "yLimit" not in decorator:
            vspan = decorator
        if vspan is not None:
            _apply_vspan_decorator(axes, axes_spec, vspan, text)
            continue

        hspan = decorator.get("AxesDecoratorHSpan")
        if hspan is None and "yLimit" in decorator and "xLimit" not in decorator:
            hspan = decorator
        if hspan is not None:
            _apply_hspan_decorator(axes, axes_spec, hspan, text)
            continue

        raise TypeError(f"Unknown AxesDecorator constructor: {decorator!r}")


def _decorator_label(decorator: dict[str, Any]) -> str | None:
    """A span's or rect's floating label. Packages written before 0.0.28
    called it `label`; they still open with their labels."""
    label = decorator.get("floatingLabel")
    return decorator.get("label") if label is None else label


def _apply_vspan_decorator(axes: Any, axes_spec: dict[str, Any], vspan: dict[str, Any], text: FigureText) -> None:
    point = _axis_limit_point(vspan["xLimit"], axes_spec["xAxis"], axes_spec["yAxis"])
    if point is not None:
        limit_axis, marker_x = point
        if limit_axis != "x":
            raise TypeError(f"AxesDecoratorVSpan requires an x-axis AxisLimit: {vspan!r}")
        marker_x = _plot_window((marker_x, marker_x), axes_spec["xAxis"])[0]
        panel_render.draw_vspan_decorator(
            axes,
            (marker_x, marker_x),
            color=vspan.get("color"),
            alpha=_to_float(vspan.get("alpha")),
            linewidth=_to_float(vspan.get("linewidth")),
            label=_decorator_label(vspan),
            label_font=text.annotation,
        )
        return
    limit_axis, raw_window = _axis_limit_window(vspan["xLimit"], axes_spec["xAxis"], axes_spec["yAxis"])
    if limit_axis != "x":
        raise TypeError(f"AxesDecoratorVSpan requires an x-axis AxisLimit: {vspan!r}")
    if raw_window is not None:
        plot_window = _plot_window(raw_window, axes_spec["xAxis"])
        panel_render.draw_vspan_decorator(
            axes,
            plot_window,
            color=vspan.get("color"),
            alpha=_to_float(vspan.get("alpha")),
            label=_decorator_label(vspan),
            label_font=text.annotation,
        )


def _apply_hspan_decorator(axes: Any, axes_spec: dict[str, Any], hspan: dict[str, Any], text: FigureText) -> None:
    point = _axis_limit_point(hspan["yLimit"], axes_spec["xAxis"], axes_spec["yAxis"])
    if point is not None:
        limit_axis, marker_y = point
        if limit_axis != "y":
            raise TypeError(f"AxesDecoratorHSpan requires a y-axis AxisLimit: {hspan!r}")
        marker_y = _plot_window((marker_y, marker_y), axes_spec["yAxis"])[0]
        panel_render.draw_hspan_decorator(
            axes,
            (marker_y, marker_y),
            color=hspan.get("color"),
            alpha=_to_float(hspan.get("alpha")),
            linewidth=_to_float(hspan.get("linewidth")),
            label=_decorator_label(hspan),
            label_font=text.annotation,
        )
        return
    limit_axis, raw_window = _axis_limit_window(hspan["yLimit"], axes_spec["xAxis"], axes_spec["yAxis"])
    if limit_axis != "y":
        raise TypeError(f"AxesDecoratorHSpan requires a y-axis AxisLimit: {hspan!r}")
    if raw_window is not None:
        plot_window = _plot_window(raw_window, axes_spec["yAxis"])
        panel_render.draw_hspan_decorator(
            axes,
            plot_window,
            color=hspan.get("color"),
            alpha=_to_float(hspan.get("alpha")),
            label=_decorator_label(hspan),
            label_font=text.annotation,
        )


def _apply_rect_decorator(axes: Any, axes_spec: dict[str, Any], rect: dict[str, Any], text: FigureText) -> None:
    """Shade the box between the rect's x and y limits, without moving the axes.

    The box is added as a plain artist rather than a patch so that it does not
    take part in autoscaling: a decorator marks out a region of the data, and
    the data decides what the axes show, as with a VSpan.
    """

    x_axis, x_raw = _axis_limit_window(rect["xLimit"], axes_spec["xAxis"], axes_spec["yAxis"])
    y_axis, y_raw = _axis_limit_window(rect["yLimit"], axes_spec["xAxis"], axes_spec["yAxis"])
    if x_axis != "x" or y_axis != "y":
        raise TypeError(f"AxesDecoratorRect needs an x-axis xLimit and a y-axis yLimit: {rect!r}")
    if x_raw is None or y_raw is None:
        return
    x_window = _plot_window(x_raw, axes_spec["xAxis"])
    y_window = _plot_window(y_raw, axes_spec["yAxis"])

    panel_render.draw_rect_decorator(
        axes,
        x_window,
        y_window,
        color=rect.get("color"),
        alpha=_to_float(rect.get("alpha")),
        label=_decorator_label(rect),
        label_font=text.annotation,
    )


def _apply_arrow_annotation(axes: Any, annotation: dict[str, Any], text: FigureText) -> None:
    arrow = annotation.get("arrow")
    if arrow is None:
        return
    start = _plot_point(arrow.get("start"))
    end = _plot_point(arrow.get("end"))
    if start is None or end is None:
        return

    label = annotation.get("label") or ""
    color = annotation.get("color") or _DEFAULT_DECORATOR_COLOR
    if abs(start[0] - end[0]) < 1e-12 and abs(start[1] - end[1]) < 1e-12:
        axes.scatter(
            [end[0]],
            [end[1]],
            color=color,
            edgecolors="white",
            linewidths=0.8,
            s=46,
            zorder=5,
        )
        if label:
            axes.annotate(
                text=label,
                xy=end,
                xytext=_point_label_offset(annotation),
                textcoords="offset points",
                color=color,
                fontproperties=text.annotation,
                ha="left",
                va="center",
                annotation_clip=True,
            )
        return

    axes.annotate(
        text=label,
        xy=end,
        xytext=_arrow_label_position(start, end, label),
        textcoords="data",
        arrowprops={"arrowstyle": "->", "color": color, "linewidth": 1.8},
        color=color,
        fontproperties=text.annotation,
        ha="center",
        va="center",
        annotation_clip=True,
    )


def _format_axis(axes: Any, axis_binding: dict[str, Any], orientation: str) -> None:
    calendar = _axis_calendar(axis_binding)
    if orientation == "x" and calendar == "monthOrdinal1970":
        _format_month_ordinal_axis(axes)
    if orientation == "x" and _axis_is_utc(axis_binding):
        _format_matplotlib_date_axis(axes)


def _axis_is_utc(axis_binding: dict[str, Any]) -> bool:
    """A timeSeries axis whose coordinates are matplotlib date numbers.

    That is every timeSeries axis except the two that draw period ordinals
    (CalendarDay, monthOrdinal1970): the UTC limits, an absolute time index
    (refs.time_axis_affine) and a matplotlibDateNumber column all land in
    days since the epoch, and CalendarDay's ordinals are converted to it
    before drawing (_plot_x_values), so the date formatter fits them too.
    """
    return axis_data_type_kind(axis_binding) == "timeSeries" and _axis_calendar(axis_binding) != "monthOrdinal1970"


def _label_log_axis(axis: Any) -> None:
    """Label a log axis at 1, 2 and 5 times each power of ten, as plain numbers.

    Matplotlib's default labels only the powers themselves, as 10² and 10³,
    which leaves a five-fold rise with one label to read it by.
    """

    axis.set_major_locator(LogLocator(base=10.0, subs=(1.0, 2.0, 5.0)))
    axis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,g}"))
    axis.set_minor_formatter(NullFormatter())


def _format_month_ordinal_axis(axes: Any) -> None:
    """A monthly calendar axis (months since January 1970): see date_axis."""
    format_month_ordinal_axis(axes.xaxis)
    axes.xaxis.set_minor_locator(MultipleLocator(1))
    axes.grid(True, which="minor", axis="x", color="#eeeeee", linewidth=0.45)


def _format_matplotlib_date_axis(axes: Any) -> None:
    """A UTC axis: as many ticks as fit, each labelled at its own resolution
    (the year, the month, the day, the time), with the larger unit said where
    it starts or changes rather than on every tick. See date_axis."""
    format_date_axis(axes.xaxis)
    axes.tick_params(axis="x", labelrotation=0)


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


class _UpdateTaskSignals(QObject):
    finished = Signal(object)  # a Release, a Path, or the Exception that stopped it
    progress = Signal(int, int)


class _UpdateCheckTask(QRunnable):
    """Asks GitHub for the latest release, off the GUI thread."""

    def __init__(self) -> None:
        super().__init__()
        self.signals = _UpdateTaskSignals()

    def run(self) -> None:
        try:
            self.signals.finished.emit(updates.fetch_latest_release())
        except Exception as error:  # reported to the user, whatever it was
            logger.exception("Update check failed")
            self.signals.finished.emit(error)


class _InstallerDownloadTask(QRunnable):
    """Downloads one release asset and checks it against the release's checksums."""

    def __init__(self, release: "updates.Release", asset_name: str, url: str, destination: Path) -> None:
        super().__init__()
        self.release = release
        self.asset_name = asset_name
        self.url = url
        self.destination = destination
        self.signals = _UpdateTaskSignals()

    def run(self) -> None:
        try:
            expected = updates.expected_sha256(self.release, self.asset_name)
            updates.download(self.url, self.destination, progress=self.signals.progress.emit)
            if expected is not None and updates.sha256_of(self.destination) != expected:
                self.destination.unlink(missing_ok=True)
                raise updates.UpdateError(
                    f"{self.asset_name} did not match the release's published checksum; not installing it."
                )
            self.signals.finished.emit(self.destination)
        except Exception as error:
            logger.exception("Update download failed")
            self.signals.finished.emit(error)


class UpdateDialog(QDialog):
    """A newer release, its notes, and the way to it that fits this install.

    A Windows installer is fetched, checked and run silently, relaunching the
    app after; a Python-package install is upgraded in place with the tool
    that installed it, then offered a restart; the other bundles are pointed
    at the download, since nothing can swap them from inside.
    """

    def __init__(
        self,
        parent: QWidget | None,
        *,
        release: "updates.Release",
        current: str,
        kind: "updates.InstallKind",
    ) -> None:
        super().__init__(parent)
        self.release = release
        self.current = current
        self.kind = kind
        self._process: QProcess | None = None
        self.setWindowTitle("Update Limelight")
        self.resize(560, 460)

        layout = QVBoxLayout(self)
        heading = QLabel(f"<b>Limelight {release.version} is available.</b>")
        layout.addWidget(heading)
        layout.addWidget(
            QLabel(f"You have {current}, installed via {updates.describe_install(kind)}.")
        )
        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        self.notes.setMarkdown(release.notes or "_No release notes._")
        layout.addWidget(self.notes, 1)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.hide()
        layout.addWidget(self.output, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        buttons = QDialogButtonBox()
        self.update_button = buttons.addButton(self._update_button_text(), QDialogButtonBox.ButtonRole.AcceptRole)
        self.update_button.clicked.disconnect()
        self.update_button.clicked.connect(self._apply)
        page_button = buttons.addButton("Release Page", QDialogButtonBox.ButtonRole.ActionRole)
        page_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(release.page_url)))
        self.close_button = buttons.addButton("Later", QDialogButtonBox.ButtonRole.RejectRole)
        self.close_button.clicked.connect(self.reject)
        layout.addWidget(buttons)
        if kind is updates.InstallKind.SOURCE_CHECKOUT:
            # Nothing to download: the checkout moves with git. Say how, and
            # offer no button that would replace it with a release.
            folder = updates.editable_checkout()
            self.update_button.hide()
            self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.status.setText(
                "This copy runs from a source checkout. To update it, run in a terminal:\n"
                + updates.checkout_update_command(folder or Path("<checkout>"))
            )

    def _update_button_text(self) -> str:
        if self.kind is updates.InstallKind.WINDOWS_INSTALLER:
            return "Update Now"
        if self.kind.updates_in_place:
            return "Upgrade Now"
        return "Open Download"

    def _apply(self) -> None:
        if self.kind is updates.InstallKind.WINDOWS_INSTALLER:
            self._apply_windows_installer()
        elif self.kind.updates_in_place:
            self._apply_python_package()
        else:
            asset = updates.installer_asset(self.release, self.kind)
            QDesktopServices.openUrl(QUrl(asset[1] if asset else self.release.page_url))
            self.accept()

    # ---- Windows: run the installer over the top ----
    def _apply_windows_installer(self) -> None:
        asset = updates.installer_asset(self.release, self.kind)
        if asset is None:
            self.status.setText("This release has no Windows installer; opening its page instead.")
            QDesktopServices.openUrl(QUrl(self.release.page_url))
            return
        name, url = asset
        self.update_button.setEnabled(False)
        self.status.setText(f"Downloading {name}...")
        task = _InstallerDownloadTask(self.release, name, url, updates.download_directory() / name)
        task.signals.progress.connect(self._show_download_progress)
        task.signals.finished.connect(self._run_installer)
        QThreadPool.globalInstance().start(task)

    def _show_download_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.status.setText(f"Downloading... {100 * done // total}% of {total / 1e6:.1f} MB")
        else:
            self.status.setText(f"Downloading... {done / 1e6:.1f} MB")

    def _run_installer(self, outcome: object) -> None:
        if isinstance(outcome, Exception):
            self.status.setText(str(outcome))
            self.update_button.setEnabled(True)
            return
        installer = outcome
        self.status.setText("Starting the installer; Limelight will close and reopen when it is done.")
        try:
            updates.launch_windows_installer(installer, relaunch=Path(sys.executable))
        except updates.UpdateError as error:
            self.status.setText(str(error))
            self.update_button.setEnabled(True)
            return
        QApplication.instance().quit()

    # ---- pip / uv: upgrade the package in place ----
    def _apply_python_package(self) -> None:
        try:
            command = updates.python_upgrade_command(self.kind, self.release.version)
        except updates.UpdateError as error:
            self.status.setText(str(error))
            return
        self.update_button.setEnabled(False)
        self.notes.hide()
        self.output.show()
        self.output.appendPlainText("$ " + " ".join(command))
        self.status.setText("Upgrading...")
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(
            lambda: self.output.appendPlainText(bytes(process.readAllStandardOutput()).decode("utf-8", "replace").rstrip())
        )
        process.finished.connect(self._python_upgrade_finished)
        process.errorOccurred.connect(lambda _: self._python_upgrade_finished(-1, QProcess.ExitStatus.CrashExit))
        self._process = process
        process.start(command[0], command[1:])

    def _python_upgrade_finished(self, exit_code: int, exit_status: object) -> None:
        if self._process is None:
            return
        process, self._process = self._process, None
        if exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            self.status.setText(
                f"The upgrade did not complete (exit code {exit_code}). "
                "You can run the command above in a terminal instead."
            )
            self.update_button.setEnabled(True)
            return
        self.status.setText(f"Limelight {self.release.version} is installed. Restart to use it?")
        self.update_button.setText("Restart Now")
        self.update_button.setEnabled(True)
        self.update_button.clicked.disconnect()
        self.update_button.clicked.connect(self._restart)

    def _restart(self) -> None:
        command = updates.relaunch_command()
        QProcess.startDetached(command[0], command[1:])
        QApplication.instance().quit()


class CacheProgressSignals(QObject):
    """Carries a large-series cache build's progress onto the GUI thread.

    Builds run wherever a figure is first drawn - a story render worker or
    the main thread - so the report goes through a signal, which Qt queues
    across threads and calls directly on the main one.
    """

    progress = Signal(str, int, int)


class CacheProgressIndicator(QWidget):
    """A status-bar widget: which large series are being cached, and how far along.

    One entry per (source, column) build in flight; the bar shows the samples
    streamed across all of them, and the widget hides itself once every
    build has finished.
    """

    LINGER_MS = 1500

    def __init__(self) -> None:
        super().__init__()
        self._builds: dict[str, tuple[int, int]] = {}
        self.label = QLabel()
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(120)
        self.bar.setFixedHeight(12)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(6)
        layout.addWidget(self.label)
        layout.addWidget(self.bar)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._hide_if_idle)
        self.hide()

    def report(self, series: str, done: int, total: int) -> None:
        self._builds[series] = (done, total)
        active = {name: (d, t) for name, (d, t) in self._builds.items() if d < t}
        done_all = sum(d for d, _ in self._builds.values())
        total_all = sum(t for _, t in self._builds.values())
        self.bar.setValue(int(1000 * done_all / total_all) if total_all else 0)
        if active:
            name = next(iter(active))
            others = f" (+{len(active) - 1} more)" if len(active) > 1 else ""
            percent = int(100 * done_all / total_all) if total_all else 0
            self.label.setText(f"Preparing large-series cache for {name}{others}: {percent}%")
            self._hide_timer.stop()
        else:
            self.label.setText("Large-series cache ready")
            self._hide_timer.start(self.LINGER_MS)
        self.show()

    def _hide_if_idle(self) -> None:
        if all(d >= t for d, t in self._builds.values()):
            self._builds.clear()
            self.hide()


class RenderProgressIndicator(QWidget):
    """A status-bar widget: how many of the story's figures are being redrawn.

    A burst starts when the first figure's render goes out to the worker and
    ends when the last one lands; the label counts them ("Rendering figures:
    3 of 12") and the bar fills with them. Once the burst is over it says
    how long it took, lingers a moment, and hides.
    """

    LINGER_MS = 1500

    def __init__(self) -> None:
        super().__init__()
        self.label = QLabel()
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(120)
        self.bar.setFixedHeight(12)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(6)
        layout.addWidget(self.label)
        layout.addWidget(self.bar)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._hide_if_idle)
        self._burst_started: float | None = None
        self._idle = True
        self.hide()

    def report(self, done: int, total: int) -> None:
        pending = total - done
        if pending > 0:
            if self._idle:
                self._burst_started = perf_counter()
                self._idle = False
            self._hide_timer.stop()
            self.bar.setValue(int(1000 * done / total) if total else 0)
            self.label.setText(f"Rendering figures: {done + 1} of {total}")
            self.show()
            return
        if self._idle:
            return
        self._idle = True
        elapsed = perf_counter() - self._burst_started if self._burst_started is not None else 0.0
        self.bar.setValue(1000)
        noun = "figure" if total == 1 else "figures"
        self.label.setText(f"Rendered {total} {noun} in {elapsed:.1f} s")
        self._hide_timer.start(self.LINGER_MS)

    def _hide_if_idle(self) -> None:
        if self._idle:
            self.hide()


class LimelightWindow(QMainWindow):
    def __init__(
        self,
        package: LimelightPackage,
        manifest: dict[str, Any],
        *,
        debug_timing: bool = False,
        dbg_server_port: int | None = None,
    ) -> None:
        super().__init__()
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
        self.setWindowIcon(_application_icon())
        self.figure_view_windows: dict[tuple[str, int | None], FigureViewWindow] = {}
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
        self._remote_bar_toolbar.setVisible(bool(self.runtime.remote_files()))

        self._build_central_tabs()

        if self._dbg_server_port is not None:
            self._start_dbg_server(self._dbg_server_port)

    def _start_dbg_server(self, port: int) -> None:
        from . import dbg_server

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
        if figure_id not in self.runtime.figure_specs:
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
        has_remote = bool(self.runtime.remote_files())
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
        from . import remote_auth
        from .qt_downloads import run_off_gui_thread, summarize

        store = remote_auth.default_store()
        try:
            run_off_gui_thread(lambda: store.sign_out(resource))
        except remote_auth.SignInError as error:
            QMessageBox.warning(self, "Sign Out", str(error))
        self.remote_bar.show_summary(summarize(self.runtime, store))

    def _report_cache_progress(self, source_id: str, column: str, done: int, total: int) -> None:
        # Runs on whichever thread is building the cache; only the signal crosses.
        self._cache_progress_signals.progress.emit(f"{source_id}['{column}']", done, total)

    def _on_cache_progress(self, series: str, done: int, total: int) -> None:
        self._cache_progress.report(series, done, total)
        # A build on the main thread (an interactive figure's first draw)
        # blocks the event loop, so nothing would repaint until it finished;
        # let paint events through, but not the user's clicks.
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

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
            (self._build_figures_tab(), "Figures", bool(self._plot_spec_ids())),
            (self._build_tables_tab(), "Tables", bool(self._table_spec_ids())),
            (self._build_data_tab(), "Data", bool(runtime.sources)),
            (self._build_control_parameters_tab(), "Parameters", bool(runtime.control_parameters)),
        ):
            index = tabs.addTab(widget, title)
            tabs.setTabVisible(index, has_content)
        self.tabs = tabs
        self.setCentralWidget(tabs)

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
            manifest = package.manifest_json()
            validate_manifest_semantics(manifest)
        except (FileNotFoundError, LimelightError, OSError) as error:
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
        task = _UpdateCheckTask()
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
        dialog = QDialog(self)
        dialog.setWindowTitle("Document Information")
        layout = QVBoxLayout(dialog)

        tabs = QTabWidget()
        tabs.addTab(self._document_information_page(), "Document")
        tabs.addTab(_typography_page(self.runtime), "Typography")
        tabs.addTab(_spacing_page(self.runtime), "Spacing")
        layout.addWidget(tabs, stretch=1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)

        dialog.resize(780, 640)
        dialog.exec()

    def _document_information_page(self) -> QWidget:
        project = self.runtime.manifest["project"]
        authors = project.get("authors") or []
        lines = [
            f"Title: {project['title']}",
        ]
        subtitle = optional_field(project, "subtitle")
        if subtitle:
            lines.append(f"Subtitle: {subtitle}")
        description = optional_field(project, "description")
        if description:
            lines.append(f"Description: {description}")
        lines.append(f"Authors: {', '.join(authors) if authors else '(none)'}")
        lines.append(f"Created: {optional_field(project, 'created') or '(unknown)'}")
        lines.append(f"Updated: {optional_field(project, 'updated') or '(unknown)'}")
        document_version = optional_field(project, "documentVersion")
        lines.append(f"Document version: {f'v{document_version}' if document_version else '(unversioned)'}")
        lines.append(f"Limelight schema version: v{self.runtime.manifest['limelightVersion']}")
        lines.append(f"Manifest SHA: {self.runtime.manifest_sha8}")
        metadata = metadata_entries(self.runtime.manifest)
        if metadata:
            lines.append("")
            lines.append("Metadata:")
            lines.extend(f"  {entry['name']} ({entry['type']}): {entry['value']}" for entry in metadata)

        page = QWidget()
        layout = QVBoxLayout(page)

        info_label = QLabel("\n".join(lines))
        info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(info_label)

        sources = self.runtime.manifest.get("sources") or []
        provenance_rows = []
        for source in sources:
            provenance = source.get("provenance")
            if not provenance:
                continue
            provenance_rows.append(
                (
                    optional_field(source, "title") or source["id"],
                    optional_field(provenance, "origin") or "",
                    optional_field(provenance, "releaseDate") or "",
                    optional_field(provenance, "url") or "",
                )
            )

        if provenance_rows:
            layout.addWidget(_section_label("Data sources"))

            table = QTableWidget(len(provenance_rows), 4)
            table.setHorizontalHeaderLabels(["Source", "Origin", "Release date", "URL"])
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            for row_index, (title, origin, release_date, url) in enumerate(provenance_rows):
                table.setItem(row_index, 0, QTableWidgetItem(title))
                table.setItem(row_index, 1, QTableWidgetItem(origin))
                table.setItem(row_index, 2, QTableWidgetItem(release_date))
                if url:
                    link_label = QLabel(f'<a href="{html.escape(url)}">{html.escape(url)}</a>')
                    link_label.setOpenExternalLinks(True)
                    table.setCellWidget(row_index, 3, link_label)
                else:
                    table.setItem(row_index, 3, QTableWidgetItem(""))
            table.resizeColumnsToContents()
            layout.addWidget(table, stretch=1)
        else:
            layout.addStretch(1)
        return page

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
        renderers = story_pdf_renderers(self.runtime, figure_options)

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
                renderers,
                destination,
                on_figure_progress=report_figure_progress,
            )
        except PdfExportError as error:
            progress.close()
            if not progress.wasCanceled():
                QMessageBox.warning(self, "Export to PDF", str(error))
            return
        except (LimelightError, OSError) as error:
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

    def _plot_spec_ids(self) -> list[str]:
        return [spec_id for spec_id in self.runtime.figure_spec_order if not _is_table_view_figure(self.runtime.figure_specs[spec_id])]

    def _table_spec_ids(self) -> list[str]:
        return [spec_id for spec_id in self.runtime.figure_spec_order if _is_table_view_figure(self.runtime.figure_specs[spec_id])]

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
        for spec_id in self._table_spec_ids():
            # A table is listed under the number the story shows it at, if it shows it.
            numbers = [self.runtime.figure_view_number(view) for view in self.runtime.figure_views_for_spec(spec_id)]
            number = next((n for n in numbers if n is not None), None)
            item = QTreeWidgetItem([self.runtime.figure_view_heading(spec_id, index=number)])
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
        figure_spec = self.runtime.figure_specs[spec_id]
        table_view_spec = figure_spec["tableViewSpecs"][0]
        preview = self.runtime.table_preview(
            table_view_spec["data"],
            table_view_spec.get("columns"),
            limit=table_view_row_limit(table_view_spec),
            column_formats=table_view_column_formats(table_view_spec),
        )
        self.table_title.setText(heading)
        caption = figure_spec.get("caption") or ""
        if preview.truncated:
            caption = f"{caption}\n\nShowing {len(preview.rows):,} of {preview.total_rows:,} rows.".strip()
        if preview.unavailable:
            caption = f"{caption}\n\n{preview.unavailable}.".strip()
        self.table_caption.setText(caption)
        _populate_table_widget(self.table_widget, preview, table_view_spec, runtime=self.runtime)
        self._shown_table_id = spec_id

    def _on_save_table_csv(self) -> None:
        if self._shown_table_id is None:
            return
        source_id = self.runtime.figure_specs[self._shown_table_id]["tableViewSpecs"][0]["data"]
        path, _ = QFileDialog.getSaveFileName(self, "Save to CSV", f"{source_id}.csv", "CSV Files (*.csv)")
        if not path:
            return
        try:
            self.runtime.export_table_csv(source_id, None, path)
        except (OSError, LimelightError) as error:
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

        for source in self.runtime.manifest["sources"]:
            if "yArrays" in source:
                source_item = QTreeWidgetItem(
                    [
                        optional_field(source, "title") or source["id"],
                        "hdf source",
                        source["remote"]["url"] if source.get("remote")
                        else source["local"]["path"] if source.get("local")
                        else source["path"],
                        "",
                    ]
                )
                source_item.setData(0, Qt.UserRole, ("table", source["id"]))
                tree.addTopLevelItem(source_item)
                for y_array in source["yArrays"]:
                    array_schema = y_array["schema"]
                    array_item = QTreeWidgetItem(
                        [
                            optional_field(array_schema, "label") or array_schema["name"],
                            array_schema["dtype"],
                            optional_field(array_schema, "unit") or "",
                            "",
                        ]
                    )
                    array_item.setData(0, Qt.UserRole, ("array", source["id"], array_schema["name"]))
                    source_item.addChild(array_item)
                source_item.setExpanded(True)
                continue

            source_item = QTreeWidgetItem(
                [
                    optional_field(source, "title") or source["id"],
                    "source",
                    source["path"],
                    "",
                ]
            )
            source_item.setData(0, Qt.UserRole, ("table", source["id"]))
            tree.addTopLevelItem(source_item)
            for array in source.get("schema") or []:
                array_item = QTreeWidgetItem(
                    [
                        optional_field(array, "label") or array["name"],
                        array["dtype"],
                        optional_field(array, "unit") or "",
                        "",
                    ]
                )
                array_item.setData(0, Qt.UserRole, ("array", source["id"], array["name"]))
                source_item.addChild(array_item)
            source_item.setExpanded(True)

        tree.resizeColumnToContents(0)
        return panel

    def _build_control_parameters_tab(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        form = QFormLayout()
        layout.addLayout(form)
        layout.addStretch(1)

        for parameter_id, parameter in self.runtime.control_parameters.items():
            kind = control_parameter_data_type_kind(parameter)
            data_type_payload = control_parameter_data_type_payload(parameter)
            current_value = self.runtime.control_parameter_value(parameter_id)
            label_text = parameter.get("label") or parameter_id

            if kind == "discrete":
                combo = QComboBox()
                for option in data_type_payload["options"]:
                    combo.addItem(option["label"] or option["value"], option["value"])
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
                _, minimum, maximum = control_parameter_default_min_max(data_type_payload, kind)
                spin_box = QSpinBox()
                spin_box.setRange(
                    minimum if minimum is not None else -2_147_483_648,
                    maximum if maximum is not None else 2_147_483_647,
                )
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
                _, minimum, maximum = control_parameter_default_min_max(data_type_payload, kind)
                double_spin_box = QDoubleSpinBox()
                double_spin_box.setDecimals(6)
                double_spin_box.setRange(
                    _to_float(minimum) if minimum is not None else -1e18,
                    _to_float(maximum) if maximum is not None else 1e18,
                )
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

            if kind == "time":
                line_edit = QLineEdit(str(current_value) if current_value is not None else "")
                line_edit.editingFinished.connect(
                    lambda control_line_edit=line_edit, selected_parameter=parameter_id: (
                        self._control_parameter_widget_changed(selected_parameter, control_line_edit.text())
                    )
                )
                form.addRow(label_text, line_edit)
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
        self._figure_spec_order = self._plot_spec_ids()
        first_selectable: QTreeWidgetItem | None = None

        for figure_spec_id in self._figure_spec_order:
            spec_item = QTreeWidgetItem([self.runtime.figure_view_heading(figure_spec_id)])
            spec_item.setData(0, Qt.UserRole, figure_spec_id)
            figure_view_tree.addTopLevelItem(spec_item)
            if first_selectable is None:
                first_selectable = spec_item

            for figure_view in self.runtime.figure_views_for_spec(figure_spec_id):
                number = self.runtime.figure_view_number(figure_view)
                # An unnumbered view is one the story never shows, so its id is
                # the only thing that tells it from its siblings.
                word = figure_spec_label(self.runtime.figure_specs[figure_spec_id])
                label = f"{word} {number}" if number is not None else figure_view["id"]
                view_item = QTreeWidgetItem([label])
                view_item.setData(0, Qt.UserRole, figure_spec_id)
                view_item.setData(0, FIGURE_VIEW_ID_ROLE, figure_view["id"])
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

        figure_spec_id = item.data(0, Qt.UserRole)
        figure_view_id = item.data(0, FIGURE_VIEW_ID_ROLE)
        if not figure_spec_id or figure_view_id is None:
            return figure_spec_id, None, ()

        figure_view = self.runtime.figure_views.get(figure_view_id)
        if figure_view is None:
            return figure_spec_id, None, ()
        return (
            figure_spec_id,
            self.runtime.figure_view_number(figure_view),
            tuple(figure_view["actions"]),
        )

    def _show_selected_figure(self, item: QTreeWidgetItem) -> None:
        figure_spec_id, figure_view_index, figure_view_actions = self._figure_target(item)
        if figure_spec_id:
            self._show_figure(
                figure_spec_id,
                figure_view_index=figure_view_index,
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
        figure_spec_id, figure_view_index, figure_view_actions = self._figure_target(item)
        if figure_spec_id:
            self._open_or_focus_figure(
                figure_spec_id,
                figure_view_index=figure_view_index,
                figure_view_actions=figure_view_actions,
            )

    def _popout_story_figure(
        self,
        figure_id: str,
        figure_view_index: int | None,
        figure_view_actions: Sequence[dict[str, Any]],
    ) -> None:
        self._open_or_focus_figure(
            figure_id,
            figure_view_index=figure_view_index,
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
        figure_view_index: int | None = None,
        figure_view_actions: Sequence[dict[str, Any]] = (),
    ) -> None:
        if self.figure_view_title is None or self.figure_view_caption is None or self.figure_view_panel is None:
            return

        figure_spec = self.runtime.figure_specs[figure_id]
        self.figure_view_title.setText(
            self.runtime.figure_view_heading(figure_id, index=figure_view_index)
        )
        self.figure_view_caption.setText(figure_spec.get("caption") or "")
        self.figure_view_panel.show_figure(
            figure_id,
            figure_view_index=figure_view_index,
            figure_view_actions=figure_view_actions,
        )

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

    def _open_or_focus_figure(
        self,
        figure_id: str,
        *,
        figure_view_index: int | None = None,
        figure_view_actions: Sequence[dict[str, Any]] | None = None,
    ) -> None:
        resolved_index = figure_view_index
        figure_actions = tuple(
            () if figure_view_actions is None else figure_view_actions
        )
        window_key = (figure_id, resolved_index)
        window = self.figure_view_windows.get(window_key)
        if window is None:
            window = FigureViewWindow(
                self.runtime,
                figure_id,
                figure_view_index=resolved_index,
                figure_view_actions=figure_actions,
                on_closed=lambda closed_id, closed_index: self.figure_view_windows.pop((closed_id, closed_index), None),
                on_parameter_changed=self._on_parameter_changed,
            )
            window.resize(900, 650)
            self.figure_view_windows[window_key] = window

        window.show()
        window.apply_story_state(
            figure_view_index=resolved_index,
            figure_view_actions=figure_actions,
        )
        window.raise_()
        window.activateWindow()

    def _open_or_focus_table(self, source_id: str, column: str | None) -> None:
        window_key = (source_id, column)
        window = self.table_view_windows.get(window_key)
        if window is None:
            window = TableViewWindow(
                self.runtime,
                source_id,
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


_QT_ALIGNMENT = {
    "Left": Qt.AlignLeft | Qt.AlignVCenter,
    "Center": Qt.AlignCenter,
    "Right": Qt.AlignRight | Qt.AlignVCenter,
}


def _qfont_for(style: TextStyle, fonts: Mapping[str, ResolvedFont], zoom: float = 1.0) -> QFont:
    """A TextStyle as a widget font: the stack, the size in the story's pixels, the weight, the slant."""

    font = QFont()
    font.setFamilies(style.families(fonts))
    font.setPixelSize(max(1, round(style.size_px * zoom)))
    font.setWeight(QFont.Weight(style.weight))
    font.setItalic(style.italic)
    return font


def _section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label


def _read_only_table(headers: list[str], rows: list[list[str]], *, fit_rows: bool = False) -> QTableWidget:
    """A table of text; ``fit_rows`` makes it exactly as tall as its rows, for one that should not scroll."""

    table = QTableWidget(len(rows), len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    for row_index, row in enumerate(rows):
        for column_index, text in enumerate(row):
            table.setItem(row_index, column_index, QTableWidgetItem(text))
    table.resizeColumnsToContents()
    if fit_rows:
        height = table.horizontalHeader().height() + 2 * table.frameWidth()
        height += sum(table.rowHeight(row_index) for row_index in range(len(rows)))
        table.setFixedHeight(height)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return table


def _screen_face_in_use(style: TextStyle, fonts: Mapping[str, ResolvedFont]) -> str:
    """The family Qt sets a style in on this machine, marked when it is none the style asked for."""

    info = QFontInfo(_qfont_for(style, fonts))
    family = info.family()
    if family in style.families(fonts):
        return family
    return f"{family} - substitute"


def _typography_page(runtime: LimelightRuntime) -> QWidget:
    """The document's fonts and text styles, with the face each really gets here.

    A stack names fonts in order of preference; which one a reader sees
    depends on their machine. "On screen" is the family Qt lands on, which
    the widgets use and the story's web view matches from the same files;
    "In figures" is the file matplotlib draws from.
    """

    typography = runtime.typography
    fonts = runtime.fonts
    page = QWidget()
    layout = QVBoxLayout(page)

    style_rows: list[list[str]] = []
    screen_families: dict[str, None] = {}
    figure_families: dict[str, None] = {}
    for name, style in typography.styles().items():
        screen = _screen_face_in_use(style, fonts)
        figure = figure_face_in_use(style, fonts)
        screen_families.setdefault(screen, None)
        figure_families.setdefault(figure.family, None)
        weight = str(style.weight) + (" italic" if style.italic else "")
        style_rows.append([
            name,
            ", ".join(style.fonts),
            f"{style.size_pt:g}pt ({round(style.size_px, 2):g}px)",
            weight,
            screen,
            figure.describe(),
        ])

    summary = QLabel(
        f"Line height: {typography.line_height:g} × the body size. "
        f"Axis labels sit {typography.axis_label_pad_pt:g}pt from the axis, "
        f"figure titles {typography.figure_title_pad_pt:g}pt above the axes. "
        f"Maths is set in {MATHS_FONTS[typography.maths_font].family}, "
        f"at {typography.maths_scale:g} × the size of the text around it.\n"
        f"In use on screen: {', '.join(screen_families)}.\n"
        f"In use in figures: {', '.join(figure_families)}."
    )
    summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(summary)

    layout.addWidget(_section_label("Fonts"))
    font_rows: list[list[str]] = []
    for font in fonts.values():
        on_screen = "Available" if QFontDatabase.hasFamily(font.family) else "Not installed"
        figure_file = figure_font_file(font)
        in_figures = figure_file.name if figure_file is not None else "Not found"
        font_rows.append([font.id, font.family, font.source, on_screen, in_figures])
    layout.addWidget(_read_only_table(["Id", "Family", "Source", "On screen", "In figures"], font_rows, fit_rows=True))

    layout.addWidget(_section_label("Text styles"))
    layout.addWidget(
        _read_only_table(["Style", "Fonts", "Size", "Weight", "On screen", "In figures"], style_rows),
        stretch=1,
    )

    # Each syntax style as it is set: the reader's settings over the document's, property by property.
    document_syntax = {style.name: style for style in typography.syntax}
    override_syntax = {style.name: style for style in runtime.syntax_overrides}
    if document_syntax or override_syntax:
        syntax_rows: list[list[str]] = []
        for name in {**document_syntax, **override_syntax}:
            layers = [layer[name] for layer in (override_syntax, document_syntax) if name in layer]
            def setting(prop: str) -> Any:
                return next((getattr(style, prop) for style in layers if getattr(style, prop) is not None), None)
            colour, weight, italic = setting("colour"), setting("weight"), setting("italic")
            source = ("Document, overridden by your settings" if name in document_syntax else "Your settings") \
                if name in override_syntax else "Document"
            syntax_rows.append([
                name,
                colour or "",
                "" if weight is None else str(weight),
                "" if italic is None else ("Italic" if italic else "Upright"),
                source,
            ])
        layout.addWidget(_section_label("Syntax styles"))
        layout.addWidget(
            _read_only_table(["Style", "Colour", "Weight", "Slant", "From"], syntax_rows, fit_rows=True)
        )
    return page


def _spacing_page(runtime: LimelightRuntime) -> QWidget:
    """The page the story is laid out on and the vertical rhythm of its column, as declared."""

    page_geometry = runtime.declared_page_geometry
    spacing = runtime.story_spacing
    page = QWidget()
    layout = QVBoxLayout(page)

    def millimetres(value: float | None, absent: str) -> str:
        return absent if value is None else f"{value:g} mm"

    form = QFormLayout()
    form.addRow(_section_label("Page"))
    form.addRow("Width:", QLabel(millimetres(page_geometry.width_mm, "Fills the window")))
    form.addRow("Height:", QLabel(millimetres(page_geometry.height_mm, "Continuous")))
    form.addRow("Side margins:", QLabel(millimetres(page_geometry.margin_lr_mm, "")))
    form.addRow("Top and bottom margins:", QLabel(millimetres(page_geometry.margin_tb_mm, "")))
    form.addRow("Text column:", QLabel(millimetres(page_geometry.content_width_mm, "Fills the window")))
    form.addRow(_section_label("Spacing"))
    form.addRow("Between blocks:", QLabel(millimetres(spacing.block_gap_mm, "")))
    form.addRow(
        "Figure gaps (before / after):",
        QLabel(f"{millimetres(spacing.figure_gap_mm, '')} / {millimetres(spacing.effective_figure_gap_after_mm, '')}"),
    )
    form.addRow("Before a heading:", QLabel(millimetres(spacing.heading_gap_before_mm, "")))
    form.addRow("After a heading:", QLabel(millimetres(spacing.heading_gap_after_mm, "")))
    layout.addLayout(form)
    layout.addStretch(1)
    return page


def _qt_font(styles: set[str], base: QFont | None = None) -> QFont:
    font = QFont(base) if base is not None else QFont()
    if "Bold" in styles:
        font.setBold(True)
    if "Italic" in styles:
        font.setItalic(True)
    return font


_QWIDGETSIZE_MAX = 16777215  # Qt's QWIDGETSIZE_MAX: no maximum
# How tall a table in the story grows before it scrolls inside itself.
_STORY_TABLE_MAX_PX = 480

# The narrowest an auto column is squeezed to, or a share column given, in pixels.
_TABLE_MIN_COLUMN_PX = 48
_TABLE_COLUMN_PADDING_PX = 12


def _fit_auto_widths(natural: Sequence[int], available: int) -> list[int]:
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

        fitted = _fit_auto_widths(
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


def _populate_table_widget(
    table: QTableWidget,
    preview: TablePreview,
    table_view_spec: dict[str, Any] | None = None,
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
        header_base = _qfont_for(runtime.typography.table_header, runtime.fonts, zoom)
        cell_base = _qfont_for(runtime.typography.table_cell, runtime.fonts, zoom)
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
    # source's raw data keeps both, as a data grid does.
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


def _is_table_view_figure(figure_spec: dict[str, Any]) -> bool:
    return bool(figure_spec["tableViewSpecs"])


class TableViewWindow(QMainWindow):
    def __init__(
        self,
        runtime: LimelightRuntime,
        source_id: str,
        column: str | None,
        *,
        on_closed: Callable[[str, str | None], None],
    ) -> None:
        super().__init__()
        self.runtime = runtime
        self.source_id = source_id
        self.column = column
        self._on_closed = on_closed
        self.setWindowIcon(_application_icon())

        preview = runtime.table_preview(source_id, column, limit=2000)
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
        _populate_table_widget(table, preview)
        layout.addWidget(table, stretch=1)

        save_button = QPushButton("Save to CSV")
        save_button.clicked.connect(self._on_save_csv)
        layout.addWidget(save_button)

        self.setCentralWidget(content)

    def _on_save_csv(self) -> None:
        default_name = self.column or self.source_id
        path, _ = QFileDialog.getSaveFileName(self, "Save to CSV", f"{default_name}.csv", "CSV Files (*.csv)")
        if not path:
            return
        estimated_bytes = self.runtime.estimate_table_csv_size_bytes(self.source_id, self.column)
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
            self.runtime.export_table_csv(self.source_id, self.column, path)
        except (OSError, LimelightError) as error:
            logger.exception("Save to CSV failed for %s", path)
            QMessageBox.critical(self, "Save to CSV", str(error))
            return
        self.statusBar().showMessage(f"Saved to {path}", 4000)

    def closeEvent(self, event: Any) -> None:
        self._on_closed(self.source_id, self.column)
        super().closeEvent(event)


class FigureViewWindow(QMainWindow):
    def __init__(
        self,
        runtime: LimelightRuntime,
        figure_id: str,
        *,
        figure_view_index: int | None = None,
        figure_view_actions: Sequence[dict[str, Any]] = (),
        on_closed: Callable[[str, int | None], None],
        on_parameter_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.runtime = runtime
        self.figure_id = figure_id
        self.figure_view_index = figure_view_index
        self._on_closed = on_closed
        self.setWindowIcon(_application_icon())

        figure_spec = self.runtime.figure_specs[figure_id]
        title = self.runtime.figure_view_heading(figure_id, index=figure_view_index)
        self.setWindowTitle(f"{title} - Limelight")

        content = QWidget()
        layout = QVBoxLayout(content)

        self.heading = QLabel(title)
        self.heading.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(self.heading)

        self.figure_view_panel = InteractiveFigureViewPanel(runtime, on_parameter_changed=on_parameter_changed)
        layout.addWidget(self.figure_view_panel, stretch=1)

        caption = QLabel(figure_spec.get("caption") or "")
        caption.setWordWrap(True)
        layout.addWidget(caption)

        self.setCentralWidget(content)
        self.figure_view_panel.show_figure(
            figure_id,
            figure_view_index=figure_view_index,
            figure_view_actions=figure_view_actions,
        )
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

    def apply_story_state(
        self,
        *,
        figure_view_index: int | None = None,
        figure_view_actions: Sequence[dict[str, Any]],
    ) -> None:
        self.figure_view_index = figure_view_index
        title = self.runtime.figure_view_heading(self.figure_id, index=figure_view_index)
        self.setWindowTitle(f"{title} - Limelight")
        self.heading.setText(title)
        self.figure_view_panel.show_figure(
            self.figure_id,
            figure_view_index=figure_view_index,
            figure_view_actions=figure_view_actions,
        )

    def closeEvent(self, event: Any) -> None:
        self.figure_view_panel.dispose()
        self._on_closed(self.figure_id, self.figure_view_index)
        super().closeEvent(event)

    def redraw(self) -> None:
        self.figure_view_panel.redraw()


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
            [str, int | None, Sequence[dict[str, Any]]],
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
        self.figure_view_index: int | None = None
        self.figure_view_actions: tuple[dict[str, Any], ...] = ()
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
        figure_view_index: int | None = None,
        figure_view_actions: Sequence[dict[str, Any]],
    ) -> None:
        self.figure_id = figure_id
        self.figure_view_index = figure_view_index
        self.figure_view_actions = tuple(figure_view_actions)
        figure_spec = self.runtime.figure_specs.get(figure_id)
        caption = (
            self.runtime.figure_view_caption_markup(figure_id, index=figure_view_index)
            if figure_spec is not None
            else ""
        )
        self.caption.setText(caption)
        self.caption.setVisible(bool(caption))
        if figure_spec is not None and _is_table_view_figure(figure_spec):
            self.heading.setText(figure_spec["title"])
            self.heading.show()
            self._show_table(figure_spec)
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
        self.caption.setFont(_qfont_for(typography.caption, fonts, self._zoom))
        self.caption.setContentsMargins(0, round(5 * self._zoom), 0, 0)
        self.render_status.setFont(_qfont_for(typography.table_note, fonts, self._zoom))
        self.heading.setFont(_qfont_for(typography.table_heading, fonts, self._zoom))
        if self.mode == "table" and self.figure_id is not None:
            figure_spec = self.runtime.figure_specs.get(self.figure_id)
            if figure_spec is not None:
                self._show_table(figure_spec)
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
            figure_spec = self.runtime.figure_specs.get(self.figure_id) if self.figure_id is not None else None
            if figure_spec is not None:
                self._show_table(figure_spec)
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

        figure_spec = self.runtime.figure_specs.get(self.figure_id) if self.figure_id is not None else None
        column = max(320, self.width())
        width = figure_width_px(figure_spec, column, CSS_PIXELS_PER_INCH * self._zoom)
        return width, max(1, int(width * figure_aspect(figure_spec)))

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
            self.figure_view_index,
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
            figure_view_index=self.figure_view_index,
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

    def _show_table(self, figure_spec: dict[str, Any]) -> None:
        self.mode = "table"
        self.render_timer.stop()
        if self.plot_panel is not None:
            self.plot_panel.hide()
        self.image_label.hide()
        table_view_spec = figure_spec["tableViewSpecs"][0]
        preview = self.runtime.table_preview(
            table_view_spec["data"],
            table_view_spec.get("columns"),
            limit=table_view_row_limit(table_view_spec),
            column_formats=table_view_column_formats(table_view_spec),
        )
        _populate_table_widget(self.table, preview, table_view_spec, runtime=self.runtime, zoom=self._zoom)
        # In the scrolling story a table shows all its rows, up to a screenful;
        # a longer one scrolls inside itself from there.
        _, content_height = self.table._ll_column_sizer.content_size()
        self.table.setMinimumHeight(min(content_height, _STORY_TABLE_MAX_PX))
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
        parameter_signature = _parameter_signature(self.runtime)
        key = _static_figure_view_key(
            self.figure_id,
            figure_view_index=self.figure_view_index,
            figure_view_actions=self.figure_view_actions,
            parameter_signature=parameter_signature,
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
            figure_view_index=self.figure_view_index,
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
        project = runtime.manifest["project"]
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
        subtitle = optional_field(project, "subtitle")
        if subtitle is not None:
            self._add_text(subtitle, 18.0, f"color: {COVER_TEXT_COLOUR};")
        if project["authors"]:
            self._add_text(", ".join(project["authors"]), 12.0, f"color: {COVER_TEXT_COLOUR};")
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
                f"{entry.label} {entry.number}. {entry.caption}",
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
            [str, Sequence[str], Sequence[str], Sequence[dict[str, Any]]],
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
                    figure_view_index=payload[1].index,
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

        direction = _zoom_direction_of_wheel(event)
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
        if StoryMarkdownRenderer is None:
            return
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

            figure_view_state = _figure_view_state_from_block(self.runtime, block)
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


def _figure_natural_size_px(runtime: LimelightRuntime, figure_spec: dict[str, Any]) -> tuple[int, int]:
    """The pixels a figure is drawn at on a story column at screen resolution."""
    column = runtime.page_geometry.content_width_px(CSS_PIXELS_PER_INCH) or int(7.2 * CSS_PIXELS_PER_INCH)
    width = figure_width_px(figure_spec, column, CSS_PIXELS_PER_INCH)
    return width, max(1, int(width * figure_aspect(figure_spec)))


class InteractiveFigureViewPanel(QWidget):
    def __init__(self, runtime: LimelightRuntime, *, on_parameter_changed: Callable[[], None] | None = None) -> None:
        super().__init__()
        self.runtime = runtime
        self.on_parameter_changed = on_parameter_changed
        self.figure_id: str | None = None
        self.figure_view_index: int | None = None
        self.figure_view_actions: tuple[dict[str, Any], ...] = ()
        self.parameter_signature: tuple[tuple[str, str], ...] = ()
        self._zoom_syncs: list[Any] = []
        self._hover_points: list[_HoverPoint] = []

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

    def show_figure(
        self,
        figure_id: str | None,
        *,
        figure_view_index: int | None = None,
        figure_view_actions: Sequence[dict[str, Any]] = (),
    ) -> None:
        next_figure_view_actions = tuple(figure_view_actions)
        if (
            self.figure_id == figure_id
            and self.figure_view_index == figure_view_index
            and self.figure_view_actions == next_figure_view_actions
            and self.parameter_signature == self._parameter_signature()
        ):
            return
        self.figure_id = figure_id
        self.figure_view_index = figure_view_index
        self.figure_view_actions = next_figure_view_actions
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
        return _parameter_signature(self.runtime)

    def _redraw_contents(self) -> None:
        self._disconnect_zoom_syncs()
        self._hover_points = []
        QToolTip.hideText()
        self._clear_controls()
        self.controls_container.hide()

        figure_spec = self.runtime.figure_specs.get(self.figure_id) if self.figure_id is not None else None
        if figure_spec is not None:
            self._show_controls(figure_controls(figure_spec))

        if figure_spec is not None and _is_table_view_figure(figure_spec):
            self.toolbar.hide()
            self.canvas.hide()
            table_view_spec = figure_spec["tableViewSpecs"][0]
            preview = self.runtime.table_preview(
                table_view_spec["data"],
                table_view_spec.get("columns"),
                limit=table_view_row_limit(table_view_spec),
                column_formats=table_view_column_formats(table_view_spec),
            )
            _populate_table_widget(self.table, preview, table_view_spec, runtime=self.runtime)
            self.table.show()
            return

        self.table.hide()
        self.toolbar.show()
        self.canvas.show()
        # The canvas grows with its window; this is the size it asks for, and
        # so what a pop-out opens at: the figure's own, as the story draws it.
        if figure_spec is not None:
            width, height = _figure_natural_size_px(self.runtime, figure_spec)
            self.figure.set_size_inches(width / CSS_PIXELS_PER_INCH, height / CSS_PIXELS_PER_INCH, forward=True)
            self.canvas.updateGeometry()
        _render_figure_view_to_matplotlib_figure(
            self.runtime,
            self.figure,
            self.figure_id,
            figure_view_index=self.figure_view_index,
            figure_view_actions=self.figure_view_actions,
            zoom_syncs=self._zoom_syncs,
            hover_sink=self._hover_points,
        )

    def _disconnect_zoom_syncs(self) -> None:
        for zoom_sync in self._zoom_syncs:
            zoom_sync.disconnect()
        self._zoom_syncs = []

    def _on_hover(self, event: Any) -> None:
        if event.inaxes is None or event.x is None or event.y is None:
            QToolTip.hideText()
            return

        candidates = [point for point in self._hover_points if point.axes is event.inaxes]
        if not candidates:
            QToolTip.hideText()
            return

        best_point: _HoverPoint | None = None
        best_index = -1
        best_distance_sq = float("inf")
        for point in candidates:
            if point.x.size == 0:
                continue
            display = point.axes.transData.transform(np.column_stack([point.x, point.y]))
            distances_sq = (display[:, 0] - event.x) ** 2 + (display[:, 1] - event.y) ** 2
            index = int(np.argmin(distances_sq))
            distance_sq = float(distances_sq[index])
            if distance_sq < best_distance_sq:
                best_distance_sq = distance_sq
                best_point = point
                best_index = index

        if best_point is None or best_distance_sq > _HOVER_PIXEL_THRESHOLD_SQ:
            QToolTip.hideText()
            return

        x_value = float(best_point.x[best_index])
        y_value = float(best_point.y[best_index])
        x_display = _format_hover_x(x_value, best_point.x_categories, best_point.x_time)
        y_category = best_point.y_categories.label(y_value) if best_point.y_categories is not None else None
        y_display = y_category if y_category is not None else f"{y_value:.4g}"
        text = f"{best_point.label}\nx: {x_display}\ny: {y_display}"
        QToolTip.showText(QCursor.pos(), text, self.canvas)

    def dispose(self) -> None:
        self._disconnect_zoom_syncs()
        self._hover_points = []
        QToolTip.hideText()

    def _show_controls(self, form_specs: Sequence[dict[str, Any]]) -> None:
        self._clear_controls()

        rendered_any = False
        for form_spec in form_specs:
            if form_spec["title"]:
                title_label = QLabel(form_spec["title"])
                font = title_label.font()
                font.setBold(True)
                title_label.setFont(font)
                self.controls_layout.addWidget(title_label)
                rendered_any = True
            for control in form_spec["controls"]:
                if self._show_control(control):
                    rendered_any = True

        if rendered_any:
            self.controls_layout.addStretch(1)
        self.controls_container.setVisible(rendered_any)

    def _show_control(self, control: dict[str, Any]) -> bool:
        parameter_id = control["controlParameter"]
        parameter = self.runtime.control_parameters.get(parameter_id)
        if parameter is None:
            return False
        kind = control_parameter_data_type_kind(parameter)
        label = QLabel(control.get("label") or parameter.get("label") or parameter_id)

        if kind == "discrete":
            discrete_parameter = control_parameter_data_type_payload(parameter)
            combo = QComboBox()
            for option in discrete_parameter["options"]:
                combo.addItem(option["label"] or option["value"], option["value"])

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
            data_type_payload = control_parameter_data_type_payload(parameter)
            _, minimum, maximum = control_parameter_default_min_max(data_type_payload, kind)
            current_value = self.runtime.control_parameter_value(parameter_id)

            slider = QSlider(Qt.Horizontal)
            value_label = QLabel()
            row = QHBoxLayout()
            row.addWidget(slider)
            row.addWidget(value_label)
            row_container = QWidget()
            row_container.setLayout(row)

            if kind == "integer":
                lower = int(minimum) if minimum is not None else 0
                upper = int(maximum) if maximum is not None else lower + 100
                slider.setRange(lower, upper)
                current = int(current_value) if current_value is not None else lower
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
                lower_f = _to_float(minimum) if minimum is not None else 0.0
                upper_f = _to_float(maximum) if maximum is not None else lower_f + 1.0
                steps = 1000

                def _step_to_value(step: int, lower_f: float = lower_f, upper_f: float = upper_f) -> float:
                    return lower_f + (step / steps) * (upper_f - lower_f) if upper_f > lower_f else lower_f

                def _value_to_step(value: float, lower_f: float = lower_f, upper_f: float = upper_f) -> int:
                    return round((value - lower_f) / (upper_f - lower_f) * steps) if upper_f > lower_f else 0

                slider.setRange(0, steps)
                current_f = _to_float(current_value) if current_value is not None else lower_f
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

def _plot_x_values(values: Sequence[float], axis_binding: dict[str, Any]) -> list[float]:
    if _axis_calendar(axis_binding) == "CalendarDay":
        return [_calendar_day_to_matplotlib(value) for value in values]
    return list(values)


def _plot_window(window: tuple[float, float], axis_binding: dict[str, Any]) -> tuple[float, float]:
    if _axis_calendar(axis_binding) == "CalendarDay":
        return (
            _calendar_day_to_matplotlib(window[0]),
            _calendar_day_to_matplotlib(window[1]),
        )
    return window


def _hover_x_time(axis_binding: dict[str, Any]) -> str | None:
    if _axis_calendar(axis_binding) == "CalendarDay":
        return "day"
    if _axis_is_utc(axis_binding):
        return "utc"
    return None


def _axis_calendar(axis_binding: dict[str, Any]) -> str | None:
    data_type = axis_binding["dataType"]
    if not isinstance(data_type, dict):
        return None
    return data_type.get("calendar") or None


def _calendar_day_to_matplotlib(value: float) -> float:
    ordinal = round(value)
    return float(mdates.date2num(date.fromordinal(ordinal)))


def _time_limit_coordinate(value: Any, axis_binding: dict[str, Any]) -> float | None:
    parsed = _parse_time_limit(value)
    if parsed is None:
        return None
    if _axis_calendar(axis_binding) == "CalendarDay":
        return float(parsed.date().toordinal())
    if _axis_calendar(axis_binding) == "monthOrdinal1970":
        # Months since January 1970, with the day as a fraction of its month.
        days_in_month = calendar.monthrange(parsed.year, parsed.month)[1]
        fraction = (parsed.day - 1 + (parsed.hour * 3600 + parsed.minute * 60 + parsed.second) / 86400) / days_in_month
        return float((parsed.year - 1970) * 12 + parsed.month - 1) + fraction
    return float(mdates.date2num(parsed))


def _parse_time_limit(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.combine(date.fromisoformat(value), datetime.min.time())
        except ValueError:
            return None


def _plot_point(value: Any) -> tuple[float, float] | None:
    try:
        x = float(value["x"])
        y = float(value["y"])
    except (KeyError, TypeError, ValueError):
        return None
    return (x, y)


def _is_scatter_artist(artist: dict[str, Any]) -> bool:
    return refs.artist_kind(artist) == "scatter"


def _is_stem_artist(artist: dict[str, Any]) -> bool:
    return refs.artist_kind(artist) == "stem"


def _is_timeseries_artist(artist: dict[str, Any]) -> bool:
    return refs.artist_kind(artist) == "timeSeries"


def _install_timeseries_artist(runtime: LimelightRuntime, axes: Any, artist: dict[str, Any]) -> Any | None:
    from . import largeseries_bridge

    source_id, column = refs.parse_column_ref(artist["y"])
    source = runtime.sources.get(source_id)
    if source is None:
        return None

    handle = largeseries_bridge.get_or_build_cache(runtime, source_id, column, source)
    spec = largeseries_bridge.hdf_source_spec(source, runtime.package, column)
    return largeseries_bridge.install_timeseries_artist(
        axes,
        handle,
        spec,
        target_buckets=artist.get("targetBuckets"),
        color=artist.get("color"),
        fill_color=artist.get("fillColor"),
        fill_alpha=artist.get("fillAlpha"),
        missing_marker=artist.get("missingMarker"),
        missing_styles=largeseries_bridge.missing_styles_of(source),
        indicator=runtime.debug_ui,
        indicator_font=runtime.figure_text().badge,
        timing=runtime.timing,
    )


_DEFAULT_DECORATOR_COLOR = "#1f5f73"


def _arrow_label_position(
    start: tuple[float, float],
    end: tuple[float, float],
    label: str,
) -> tuple[float, float]:
    if "lag" in label.lower():
        return ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
    return start


def _point_label_offset(annotation: dict[str, Any]) -> tuple[float, float]:
    dx = annotation.get("labelOffsetDx")
    dy = annotation.get("labelOffsetDy")
    return (dx if dx is not None else 8.0, dy if dy is not None else 8.0)
