"""The rect decorator: a shaded box bounded on both axes, pfig's `Rect`,
through the writer and as the reader hands it on."""

from __future__ import annotations

from pathlib import Path

import pfig
import pytest
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from limelight import csv_dataset, Figure as BuiltFigure
from limelight.app import LimelightRuntime
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import FigureViewAction, FigureViewBuilder, LimelightProject, axes_action_add_rect_decorator


def _package_with_rect(tmp_path: Path, **rect: object) -> Path:
    project = LimelightProject(title="Rect", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"x": [0.0, 1.0, 2.0, 3.0], "y": [0.0, 10.0, 5.0, 20.0]}))
    project.add_figure(BuiltFigure.line(id="fig", title="Fig", data="src", x="x", artists=["y"]))
    bounds = {"x_lower": 1.0, "x_upper": 2.0, "y_lower": 4.0, "y_upper": 12.0}
    bounds.update(rect)
    view = FigureViewBuilder("fig", id="view")
    view.actions.append(FigureViewAction(ref="fig-plot", action=axes_action_add_rect_decorator(**bounds)))
    project.add_figure_view(view)
    folder = tmp_path / "pkg.llf"
    project.write(folder)
    return folder


def _rect(folder: Path) -> pfig.Rect:
    with open_limelight(folder) as package:
        [view] = package.figures()["fig"].views
    [action] = view.actions
    return action.decoration


def test_the_writer_makes_a_rect_with_both_ranges() -> None:
    action = axes_action_add_rect_decorator(x_lower=1.0, x_upper=2.0, y_lower=3.0, y_upper=4.0, label="box", color="red", alpha=0.5)

    assert action.decoration == pfig.Rect(x_range=pfig.NumberRange(lower=1.0, upper=2.0),
                                          y_range=pfig.NumberRange(lower=3.0, upper=4.0), label="box", color="red",
                                          alpha=0.5)


def test_date_bounds_become_a_time_range() -> None:
    action = axes_action_add_rect_decorator(x_lower="2024-01-01", x_upper="2024-02-01", y_lower=0.0, y_upper=1.0)

    # A day is its start in UTC, as the format writes a time.
    assert action.decoration.x_range == pfig.TimeRange(start="2024-01-01T00:00:00Z", end="2024-02-01T00:00:00Z")


def test_mixed_date_and_number_bounds_on_one_axis_are_refused() -> None:
    with pytest.raises(TypeError):
        axes_action_add_rect_decorator(x_lower="2024-01-01", x_upper=5.0, y_lower=0.0, y_upper=1.0)


def test_a_rect_round_trips_and_validates(tmp_path: Path) -> None:
    folder = _package_with_rect(tmp_path, label="box", color="#2a9d8f", alpha=0.25)
    with open_limelight(folder) as package:
        validate_manifest_semantics(package.manifest_json(), package.datasets(), package.figures())
    rect = _rect(folder)
    assert rect.x_range == pfig.NumberRange(lower=1.0, upper=2.0)
    assert rect.y_range == pfig.NumberRange(lower=4.0, upper=12.0)
    assert rect.label == "box"
    assert rect.alpha == 0.25


def test_a_rect_with_no_height_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="equal bounds"):
        _package_with_rect(tmp_path, y_lower=5.0, y_upper=5.0)


def test_a_rect_with_a_bad_colour_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="color: 'not-a-colour' must be a colour"):
        _package_with_rect(tmp_path, color="not-a-colour")


def test_a_rect_is_drawn_without_moving_the_axes(tmp_path: Path) -> None:
    from limelight.figure_render import _draw_plot_contents, actions_for_panel

    with open_limelight(_package_with_rect(tmp_path, x_lower=-50.0, x_upper=50.0, y_lower=-50.0, y_upper=50.0, label="box")) as package:
        manifest = package.manifest_json()
        runtime = LimelightRuntime(package, manifest)
        [(_, view)] = runtime.views.values()
        [axes_spec] = runtime.figures["fig"].figure.panels

        axes = Figure().add_subplot(111)
        actions = actions_for_panel(view.actions, axes_spec.id)
        assert actions, "the view's action should be bound to the figure's axes"
        _draw_plot_contents(runtime, axes, "fig", axes_spec, figure_view_actions=actions)

    [box] = [artist for artist in axes.get_children() if isinstance(artist, Rectangle) and artist is not axes.patch]
    assert box.get_xy() == (-50.0, -50.0)
    assert (box.get_width(), box.get_height()) == (100.0, 100.0)
    assert any(text.get_text() == "box" for text in axes.texts)

    # The data runs 0..3 and 0..20; a box far outside it must not stretch the view.
    x_lower, x_upper = axes.get_xlim()
    y_lower, y_upper = axes.get_ylim()
    assert x_lower > -10 and x_upper < 10
    assert y_lower > -10 and y_upper < 30


def test_a_views_limits_and_bands_take_dates_or_numbers() -> None:
    from limelight.writer import FigureViewBuilder

    dated = FigureViewBuilder("fig", id="v").xlim("2024-01-01", "2024-12-31").vspan("2024-04-01", "2024-06-30")
    numbered = FigureViewBuilder("fig", id="v").xlim(1.0, 2.0).vspan(1.2, 1.4)
    dated_ranges = [action.range if isinstance(action, pfig.SetLimits) else action.decoration.range
                    for action in dated.build().actions]
    numbered_ranges = [action.range if isinstance(action, pfig.SetLimits) else action.decoration.range
                       for action in numbered.build().actions]
    assert all(isinstance(range_, pfig.TimeRange) for range_ in dated_ranges) and len(dated_ranges) == 2
    assert all(isinstance(range_, pfig.NumberRange) for range_ in numbered_ranges) and len(numbered_ranges) == 2
