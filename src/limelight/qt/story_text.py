"""A story's prose: Markdown set in a web view, with MathJax, rendered off the GUI thread."""

from __future__ import annotations

import html
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Sequence

from PySide6.QtCore import (
    QEvent,
    QObject,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QDesktopServices,
)
from PySide6.QtWidgets import (
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..runtime import (
    STORY_FIGURE_CSS,
    STORY_IMAGE_CSS,
    LimelightRuntime,
    TimingProbe,
    story_rhythm_css,
    story_run_edge_css,
    story_typography_css,
)
from ..story_markdown import StoryMarkdownRenderer
from ..typography import (
    MATHS_FONTS,
)
from .common import STORY_ZOOM_KEYS, zoom_direction_of_wheel

try:
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
except ImportError:
    QWebEnginePage = object
    QWebEngineSettings = None
    QWebEngineView = None

logger = logging.getLogger(__name__)


# MathJax ships with Limelight, with the fonts it sets maths in, so a story's
# maths is set without a network (see assets/mathjax/README.md).
MATHJAX_DIR = Path(__file__).resolve().parent.parent / "assets" / "mathjax"
MATHJAX_SCRIPT = (MATHJAX_DIR / "mathjax" / "tex-svg.js").as_uri()
MATHJAX_FONTS = (MATHJAX_DIR / "fonts").as_uri()
STORY_TEXT_MIN_HEIGHT = 44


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


        if QWebEngineView is not None:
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
            self._load_story_html(story_html(result.html_body, self.runtime))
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
            self.zoomRequested.emit(zoom_direction_of_wheel(event))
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


def _story_text_block_key(block: Any) -> str:
    if isinstance(block, dict):
        return json.dumps(block, sort_keys=True)
    return str(block)


def story_html(body: str, runtime: LimelightRuntime) -> str:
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
