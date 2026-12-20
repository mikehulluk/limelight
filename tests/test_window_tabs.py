"""The main window shows a tab only when the package has something for it.

These build the real window under Qt's offscreen platform, since which tabs
exist is decided while the window is built.
"""

from __future__ import annotations
import pfig

import os
from pathlib import Path

import pytest

from limelight import csv_dataset, Figure
from limelight.reader import open_limelight
from limelight import ControlParameter, LimelightProject
from conftest import view_of

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt_app():
    # QtWebEngine has to be imported before the application exists, or the
    # first web view blocks forever; importing the app module does that.
    import limelight.qt  # noqa: F401
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _tabs(window) -> tuple[list[str], list[str]]:
    tabs = window.tabs
    titles = [tabs.tabText(i) for i in range(tabs.count())]
    shown = [t for i, t in enumerate(titles) if tabs.isTabVisible(i)]
    return titles, shown


def _open_window(qt_app, folder: Path):
    from limelight.qt.window import LimelightWindow

    with open_limelight(folder) as package:
        return LimelightWindow(package, package.manifest())


def test_a_figures_only_package_shows_just_the_figures_tab(qt_app, tmp_path: Path) -> None:
    project = LimelightProject(title="Figures only", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", columns={"x": [0.0, 1.0], "y": [1.0, 2.0]}))
    project.add_figure(Figure.line(id="fig", title="Fig", data="src", x="x", artists=["y"]))
    project.write(tmp_path / "pkg.llf")

    # No story was set, so none is written: the package is its figures.
    assert (tmp_path / "pkg.llf" / "story" / "index.md").read_text() == ""

    window = _open_window(qt_app, tmp_path / "pkg.llf")
    try:
        titles, shown = _tabs(window)
        assert titles == ["Story", "Figures", "Tables", "Data", "Parameters"]
        assert shown == ["Figures", "Data"]
    finally:
        window.close()


def test_a_package_with_parameters_and_a_story_shows_every_tab(qt_app, tmp_path: Path) -> None:
    project = LimelightProject(title="Everything", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", columns={"x": [0.0, 1.0], "y": [1.0, 2.0]}))
    # A parameter is a figure's: one no figure's form sets is not part of the package.
    project.add_figure(Figure.line(id='fig', title='Fig', data='src', x='x', artists=['y'], forms=[pfig.Form(controls=[pfig.Slider(parameter='gain')])]))
    project.add_control_parameter(ControlParameter.float(id="gain", label="Gain", default=1.0, min=0.0, max=2.0))
    project.set_story_markdown("# A story\n\nWith a paragraph.\n", base_dir=tmp_path)
    project.write(tmp_path / "pkg.llf")

    window = _open_window(qt_app, tmp_path / "pkg.llf")
    try:
        _, shown = _tabs(window)
        assert shown == ["Story", "Figures", "Data", "Parameters"]
        assert window.help_button.text() == "Help"
    finally:
        window.close()


def _package_with_a_table(tmp_path: Path, *, with_plot: bool) -> Path:


    project = LimelightProject(title="Tables", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", columns={"x": [0.0, 1.0, 2.0], "y": [1.0, 2.0, 4.0]}))
    if with_plot:
        project.add_figure(Figure.line(id="fig", title="Fig", data="src", x="x", artists=["y"]))
    project.add_figure(Figure(id='tbl', title='Values', caption='Every value.', table=pfig.Table(data='src', columns=['x', 'y'])))
    project.add_view(view_of(project, 'tbl', id='tbl-view'))
    project.set_story_markdown("# Story\n\n@figure(tbl-view)\n", base_dir=tmp_path)
    project.write(tmp_path / "pkg.llf")
    return tmp_path / "pkg.llf"


def test_tables_have_a_tab_of_their_own_and_plots_keep_the_figures_tab(qt_app, tmp_path: Path) -> None:
    window = _open_window(qt_app, _package_with_a_table(tmp_path, with_plot=True))
    try:
        _, shown = _tabs(window)
        assert shown == ["Story", "Figures", "Tables", "Data"]

        figures = [window.figure_view_tree.topLevelItem(i).text(0) for i in range(window.figure_view_tree.topLevelItemCount())]
        tables = [window.table_tree.topLevelItem(i).text(0) for i in range(window.table_tree.topLevelItemCount())]
        assert figures == ["Fig"]
        # Listed under the number the story shows it at.
        assert tables == ["Table 1. Values"]
    finally:
        window.close()


def test_the_tables_tab_opens_on_the_first_table(qt_app, tmp_path: Path) -> None:
    window = _open_window(qt_app, _package_with_a_table(tmp_path, with_plot=True))
    try:
        table = window.table_widget
        assert window.table_title.text() == "Table 1. Values"
        assert window.table_caption.text() == "Every value."
        assert table.rowCount() == 3
        assert [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())] == ["x", "y"]
    finally:
        window.close()


def test_a_package_of_tables_alone_has_no_figures_tab(qt_app, tmp_path: Path) -> None:
    window = _open_window(qt_app, _package_with_a_table(tmp_path, with_plot=False))
    try:
        _, shown = _tabs(window)
        assert "Figures" not in shown
        assert "Tables" in shown
    finally:
        window.close()


def test_cache_progress_indicator_shows_builds_and_hides_when_done(qt_app) -> None:
    from limelight.qt.progress import CacheProgressIndicator

    indicator = CacheProgressIndicator()
    indicator.LINGER_MS = 0
    assert indicator.isHidden()

    indicator.report("big['y']", 250, 1000)
    assert not indicator.isHidden()
    assert "big['y']" in indicator.label.text() and "25%" in indicator.label.text()

    indicator.report("other['z']", 0, 1000)
    assert "+1 more" in indicator.label.text()

    indicator.report("big['y']", 1000, 1000)
    assert "other['z']" in indicator.label.text() and "+1 more" not in indicator.label.text()

    indicator.report("other['z']", 1000, 1000)
    assert "ready" in indicator.label.text()
    indicator._hide_if_idle()
    assert indicator.isHidden()


def test_window_routes_cache_progress_to_its_status_bar(qt_app, tmp_path: Path) -> None:
    project = LimelightProject(title="Progress", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", columns={"x": [1.0, 2.0], "y": [3.0, 4.0]}))
    project.add_figure(Figure.line(id="fig", title="Fig", data="src", x="x", artists=["y"]))
    folder = tmp_path / "pkg.limelight"
    project.write(folder)

    window = _open_window(qt_app, folder)
    try:
        assert window.runtime.cache_progress is not None
        window.runtime.cache_progress("big", "y", 1, 4)
        qt_app.processEvents()
        assert "big['y']" in window._cache_progress.label.text()
        assert "25%" in window._cache_progress.label.text()
    finally:
        window.close()


def test_ctrl_wheel_over_a_figure_zooms_the_story(qt_app, tmp_path: Path) -> None:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    from limelight.qt.common import STORY_ZOOM_STEPS
    from limelight.qt.story_figures import StoryFigureViewPanel

    project = LimelightProject(title="Zoom", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", columns={"x": [1.0, 2.0], "y": [3.0, 4.0]}))
    project.add_figure(Figure.line(id="fig", title="Fig", data="src", x="x", artists=["y"]))
    project.add_view(view_of(project, 'fig', id='fig-view'))
    view = "@figure(fig-view)"
    project.set_story_markdown(f"# Story\n\n{view}\n", base_dir=tmp_path)
    folder = tmp_path / "pkg.limelight"
    project.write(folder)

    window = _open_window(qt_app, folder)
    try:
        story = window.story_blocks
        assert story is not None
        qt_app.processEvents()
        figures = [
            story.layout.itemAt(i).widget()
            for i in range(story.layout.count())
            if isinstance(story.layout.itemAt(i).widget(), StoryFigureViewPanel)
        ]
        assert figures, "the story should hold the figure block"
        assert story._zoom == 1.0

        def wheel(widget, steps: int, ctrl: bool) -> bool:
            modifiers = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
            event = QWheelEvent(
                QPointF(5, 5), widget.mapToGlobal(QPoint(5, 5)), QPoint(0, 0), QPoint(0, 120 * steps),
                Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False,
            )
            qt_app.sendEvent(widget, event)
            return event.isAccepted()

        # A static figure is an image label that ignores the wheel, which the
        # window system then hands up to the story's viewport; sendEvent does
        # no such climbing, so the test delivers where the climb ends.
        assert not wheel(figures[0].image_label, +1, ctrl=True)
        wheel(story.viewport(), +1, ctrl=True)
        assert story._zoom == STORY_ZOOM_STEPS[STORY_ZOOM_STEPS.index(1.0) + 1]
        wheel(story.viewport(), -1, ctrl=True)
        assert story._zoom == 1.0
        # A plain wheel scrolls rather than zooms.
        wheel(story.viewport(), +1, ctrl=False)
        assert story._zoom == 1.0

        # In Explore mode the matplotlib canvas keeps every wheel event, so a
        # Ctrl+wheel over the plot leaves the story's zoom alone.
        figures[0]._explore_inline()
        assert wheel(figures[0].plot_panel.canvas, +1, ctrl=True)
        assert story._zoom == 1.0
    finally:
        window.close()


def test_story_and_popped_out_figures_draw_their_view_by_id(qt_app, tmp_path: Path) -> None:
    """Each story figure, and its pop-out, draws the view it places, looked
    up by its id: the view's limits, with the reader's parameter values."""
    from limelight import column
    from limelight.qt.story_figures import StoryFigureViewPanel

    scenario = ControlParameter.discrete(id="scenario", label="Scenario", options=[("a", "A"), ("b", "B")], default="a")
    project = LimelightProject(title="Views", authors=["Test"])
    project.add_dataset(csv_dataset(id="d", columns={
        "x": column([0.0, 1.0, 2.0, 3.0], dtype="double"), "y": column([0.0, 1.0, 4.0, 9.0], dtype="double"),
        "z": column([1.0, 2.0, 3.0, 4.0], dtype="double")}))
    project.add_figure(Figure.line(id="fig", title="Fig", data="d", x="x", artists=[
        "y", pfig.Line(data=None, y="z", label="z", visible_when=scenario.when("b"))],
        forms=[pfig.Form(controls=[scenario.dropdown()])]))
    project.add_view(view_of(project, "fig", id="zoom").xlim(0.5, 1.5))
    project.add_view(view_of(project, "fig", id="whole"))
    project.set_story_markdown("# Story\n\n@figure(zoom)\n\n@figure(whole)\n", base_dir=tmp_path)
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    def lines(figure) -> list[str]:
        return [line.get_label() for line in figure.axes[0].get_lines()]

    window = _open_window(qt_app, folder)
    try:
        story = window.story_blocks
        qt_app.processEvents()
        panels = [story.layout.itemAt(i).widget() for i in range(story.layout.count())
                  if isinstance(story.layout.itemAt(i).widget(), StoryFigureViewPanel)]
        assert [(panel.view_id, panel.figure_id, panel.figure_number) for panel in panels] == [
            ("zoom", "fig", 1), ("whole", "fig", 2)]

        # Explored in place, the story's figure is the view.
        zoom, whole = panels
        zoom._explore_inline()
        assert zoom.plot_panel.figure.axes[0].get_xlim() == pytest.approx((0.5, 1.5))
        assert lines(zoom.plot_panel.figure) == ["y"]

        # Popped out, each view has a window of its own, kept by its id.
        zoom._popout()
        whole._popout()
        assert set(window.figure_view_windows) == {("fig", "zoom"), ("fig", "whole")}
        zoomed = window.figure_view_windows[("fig", "zoom")]
        assert zoomed.windowTitle().startswith("Figure 1")
        assert zoomed.figure_view_panel.figure.axes[0].get_xlim() == pytest.approx((0.5, 1.5))
        assert window.figure_view_windows[("fig", "whole")].figure_view_panel.figure.axes[0].get_xlim() != (
            pytest.approx((0.5, 1.5)))

        # A parameter set by the reader redraws every view with it, the view's limits kept.
        assert window.runtime.set_control_parameter_value("scenario", "b")
        window._on_parameter_changed()
        assert lines(zoomed.figure_view_panel.figure) == ["y", "z"]
        assert lines(zoom.plot_panel.figure) == ["y", "z"]
        assert zoomed.figure_view_panel.figure.axes[0].get_xlim() == pytest.approx((0.5, 1.5))

        # The static render is cached by view id and the parameters' values.
        whole.redraw()
        for _ in range(200):
            qt_app.processEvents()
            if any(key[0] == "whole" for key in story.image_cache):
                break
            story.figure_pool.waitForDone(50)
        [key] = [key for key in story.image_cache if key[0] == "whole"]
        assert ("scenario", "b") in key[1]

        # The Figures tab's bare figure is the figure as written, in a window of its own.
        window._open_or_focus_figure("fig")
        assert ("fig", None) in window.figure_view_windows
    finally:
        window.close()
