"""Status-bar progress: the large-series cache and figure rendering."""

from __future__ import annotations

from time import perf_counter

from PySide6.QtCore import (
    QObject,
    QTimer,
    Signal,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QWidget,
)


class CacheProgressSignals(QObject):
    """Carries a large-series cache build's progress onto the GUI thread.

    Builds run wherever a figure is first drawn - a story render worker or
    the main thread - so the report goes through a signal, which Qt queues
    across threads and calls directly on the main one.
    """

    progress = Signal(str, int, int)


class CacheProgressIndicator(QWidget):
    """A status-bar widget: which large series are being cached, and how far along.

    One entry per (dataset, column) build in flight; the bar shows the samples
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
