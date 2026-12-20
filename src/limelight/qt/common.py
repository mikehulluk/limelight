"""Small pieces the app's widgets share: the icon, fonts, story zoom and labels."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping

from PySide6.QtCore import (
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QFont,
    QIcon,
)
from PySide6.QtWidgets import (
    QLabel,
)

from ..figure_render import configure_figure_typography
from ..runtime import (
    LimelightRuntime,
)
from ..typography import (
    ResolvedFont,
    TextStyle,
    register_fonts_with_matplotlib,
    register_fonts_with_qt,
)

logger = logging.getLogger(__name__)


# The sizes a story zooms through, either side of 1.0.
STORY_ZOOM_STEPS = (0.5, 0.67, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)

def zoom_direction_of_wheel(event: Any) -> int | None:
    """+1/-1 for a Ctrl+wheel step, None for an ordinary (scrolling) wheel."""
    if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
        return None
    return 1 if event.angleDelta().y() > 0 else -1


# Ctrl with any of these zooms the story. `Equal` is the unshifted key most
# keyboards put `+` on, and is what people actually press.
STORY_ZOOM_KEYS = {
    Qt.Key.Key_Plus: 1,
    Qt.Key.Key_Equal: 1,
    Qt.Key.Key_Minus: -1,
    Qt.Key.Key_Underscore: -1,
    Qt.Key.Key_0: 0,
}

APP_ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "limelight-icon.svg"


def register_document_fonts(runtime: LimelightRuntime) -> None:
    """Make a document's fonts known to matplotlib and Qt before anything of it is drawn.

    Called wherever a runtime is made for the app. The story's web view
    needs nothing here: its stylesheet names the files itself.
    """

    configure_figure_typography()
    register_fonts_with_matplotlib(runtime.fonts, runtime.typography)
    register_fonts_with_qt(runtime.fonts)


# The sizes a window icon is published at. An SVG icon draws at any size but
# advertises none, and Qt's X11 backend hands the window system only the
# sizes an icon advertises - so a bare SVG icon reaches the taskbar as no
# icon at all, and GNOME shows its placeholder.
_ICON_SIZES = (16, 22, 24, 32, 48, 64, 128, 256)


def application_icon() -> QIcon:
    source = QIcon(str(APP_ICON_PATH))
    if source.isNull():
        logger.warning("Limelight application icon could not be loaded from %s", APP_ICON_PATH)
        return source
    icon = QIcon()
    for size in _ICON_SIZES:
        icon.addPixmap(source.pixmap(QSize(size, size)))
    return icon


def qfont_for(style: TextStyle, fonts: Mapping[str, ResolvedFont], zoom: float = 1.0) -> QFont:
    """A TextStyle as a widget font: the stack, the size in the story's pixels, the weight, the slant."""

    font = QFont()
    font.setFamilies(style.families(fonts))
    font.setPixelSize(max(1, round(style.size_px * zoom)))
    font.setWeight(QFont.Weight(style.weight))
    font.setItalic(style.italic)
    return font


def section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label
