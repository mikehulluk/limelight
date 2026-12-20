"""Starting the app: the QApplication, its icon and message handler, and `run_qt_app`."""

from __future__ import annotations

import logging
import signal
import sys
from contextlib import contextmanager
from typing import Any, Callable

from PySide6.QtCore import (
    QTimer,
    QtMsgType,
    qInstallMessageHandler,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
)

from ..figure_render import configure_figure_typography
from ..logging_config import configure_logging
from ..manifest import Manifest
from ..reader import LimelightPackage
from .common import application_icon
from .packages import StartupPackageDialog
from .window import LimelightWindow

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

    icon = application_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    _owned_application = app
    configure_figure_typography()
    return app, True


def prompt_for_package_path() -> str | None:
    """Ask which package to open, for launches that were given no path."""

    _ensure_application()
    dialog = StartupPackageDialog()
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return dialog.selected_path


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
    manifest: Manifest,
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
