"""Captured figures with lines a control shows and hides, and with calendar-day and monthly date axes."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")

from limelight import Figure
from limelight import (
    ControlParameter,
    DropdownCtrlSpec,
    FormSpec,
    LimelightProject,
    LineArtist,
    TextControlParameterMatch,
    array,
    csv_dataset,
    mpl_subplots,
    read_dataset,
    write_dataset,
)
from limelight.figure_package import read_figure_package
from limelight.figure_package import FigurePackageError

SCENARIO = ControlParameter.discrete(id="scenario", label="Scenario", options=[("a", "A"), ("b", "B")], default="a")
FORM = FormSpec(controls=[SCENARIO.dropdown()])
T = np.linspace(0.0, 1.0, 20)


def _switched_figure() -> tuple:
    fig, ax = mpl_subplots()
    shown = ax.plot(T, np.sin(T), label="sin", visible_when=SCENARIO.when("a"))[0]
    hidden = ax.plot(T, np.cos(T), label="cos", visible_when=SCENARIO.when("b"))[0]
    dots = ax.scatter(T, np.cos(T) + 1.0, label="dots", visible_when=SCENARIO.when("b"))
    ax.legend()
    fig.configure(id="switched", title="Switched", forms=[FORM])
    return fig, ax, shown, hidden, dots


def _project() -> LimelightProject:
    return LimelightProject(title="t", authors=["tests"])


# --- control parameters -------------------------------------------------------


def test_a_parameter_made_without_a_project_gives_the_match_visible_when_takes():
    match = SCENARIO.when("b")
    assert match == TextControlParameterMatch(control_parameter="scenario", value="b")
    assert match.parameter is SCENARIO
    with pytest.raises(ValueError, match="not an option"):
        SCENARIO.when("c")


def test_a_discrete_parameter_starts_at_its_default_else_its_first_option():
    assert SCENARIO.data_type.effective_default == "a"
    first = ControlParameter.discrete(id="p", label="P", options=[("x", "X"), ("y", "Y")])
    assert first.data_type.effective_default == "x"


def test_the_same_parameter_added_twice_is_added_once_and_a_different_one_refused():
    project = _project()
    project.add_control_parameter(SCENARIO)
    project.add_control_parameter(
        ControlParameter.discrete(id="scenario", label="Scenario", options=[("a", "A"), ("b", "B")], default="a")
    )
    assert [parameter.id for parameter in project.control_parameters] == ["scenario"]
    with pytest.raises(ValueError, match="different control parameter 'scenario'"):
        project.add_control_parameter(ControlParameter.discrete(id="scenario", label="Other", options=[("a", "A")]))


def test_a_control_made_from_a_parameter_sets_it_and_carries_it():
    control = SCENARIO.dropdown()
    assert (control.id, control.control_parameter, control.parameter) == ("scenario-control", "scenario", SCENARIO)
    assert control == DropdownCtrlSpec(id="scenario-control", control_parameter="scenario")
    slider = ControlParameter.float(id="gain", label="Gain", default=1.0, min=0.0, max=2.0).slider(id="g", label="Gain")
    assert (slider.id, slider.control_parameter, slider.label) == ("g", "gain", "Gain")


# --- visible_when in capture ----------------------------------------------------


def test_visible_when_is_recorded_on_every_artist_the_call_draws():
    fig, ax, *_ = _switched_figure()
    assert [line.visible_when for line in ax.lines] == [SCENARIO.when("a"), SCENARIO.when("b")]
    assert ax.scatters[0].visible_when == SCENARIO.when("b")


def test_the_preview_shows_what_the_figure_first_shows():
    fig, ax, shown, hidden, dots = _switched_figure()
    assert shown.get_visible() and not hidden.get_visible() and not dots.get_visible()
    assert [text.get_text() for text in ax.mpl_axes.get_legend().get_texts()] == ["sin"]


def test_visible_when_takes_a_match():
    fig, ax = mpl_subplots()
    with pytest.raises(TypeError, match="takes a match"):
        ax.plot(T, T, visible_when="a")


def test_the_figure_package_carries_the_parameter_and_the_report_gets_it(tmp_path: Path):
    fig, *_ = _switched_figure()
    package = fig.write_pfig(tmp_path / "switched.pfig")
    assert [item.id for item in read_figure_package(package).package.parameters] == [SCENARIO.id]

    project = _project()
    project.add_figure_package(package)
    assert project.control_parameters == (SCENARIO,)

    declared = _project()
    declared.add_control_parameter(SCENARIO)
    declared.add_figure_package(package)
    assert declared.control_parameters == (SCENARIO,)

    other = _project()
    other.add_control_parameter(ControlParameter.discrete(id="scenario", label="Other", options=[("a", "A")]))
    with pytest.raises(FigurePackageError, match="different one under that id"):
        other.add_figure_package(package)


def test_a_captured_figures_slider_brings_its_parameter(tmp_path: Path):
    opacity = ControlParameter.float(id="opacity", label="Opacity", default=0.5, min=0.0, max=1.0)
    fig, ax = mpl_subplots()
    ax.plot(T, T)
    fig.configure(id="slider", title="Slider", forms=[FormSpec(controls=[opacity.slider()])])
    package = fig.write_pfig(tmp_path / "slider.pfig")
    assert [item.id for item in read_figure_package(package).package.parameters] == [opacity.id]

    project = _project()
    project.add_figure_package(package)
    assert project.control_parameters == (opacity,)


def test_a_builder_figure_added_to_a_report_brings_its_parameters():
    project = _project()
    project.add_dataset(csv_dataset(id="d", arrays={"x": array(T.tolist(), dtype="double"), "y": array(T.tolist(), dtype="double")}))
    project.add_figure(Figure.line(
        id="built",
        title="Built",
        data="d",
        x="x",
        artists=[LineArtist("y", visible_when=SCENARIO.when("b"))],
        forms=[FormSpec(controls=[ControlParameter.float(id="gain", label="Gain", default=1.0, min=0.0, max=2.0).slider()])],
    ))
    assert [parameter.id for parameter in project.control_parameters] == ["scenario", "gain"]


def test_a_builder_figure_package_carries_the_parameters_its_figure_uses(tmp_path: Path):
    source = csv_dataset(id="d", arrays={"x": array(T.tolist(), dtype="double"), "y": array((T * 2).tolist(), dtype="double")})
    fig = Figure.line(
        id="built",
        title="Built",
        data=source,
        x="x",
        artists=[LineArtist("y", visible_when=SCENARIO.when("b"))],
        forms=[FORM],
    )
    package = fig.write_pfig(tmp_path / "built.pfig")
    assert [item.id for item in read_figure_package(package).package.parameters] == [SCENARIO.id]


def test_a_report_with_a_discrete_parameter_without_a_default_validates(tmp_path: Path):
    no_default = ControlParameter.discrete(id="scenario", label="Scenario", options=[("a", "A"), ("b", "B")])
    fig, ax = mpl_subplots()
    ax.plot(T, T, visible_when=no_default.when("b"))
    fig.configure(id="f", title="F", forms=[FORM])
    project = _project()
    project.add_figure_package(fig.write_pfig(tmp_path / "f.pfig"))
    project.add_figure_view(id="f-view", ref="f")
    project.set_story_markdown("@figure(f-view)\n", base_dir=tmp_path)
    from limelight.reader import open_limelight
    from limelight.semantic import validate_manifest_semantics

    with open_limelight(project.write(tmp_path / "r.llf")) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets())


# --- date axes ------------------------------------------------------------------

DAYS = [dt.date(2024, 1, 1) + dt.timedelta(days=index) for index in range(20)]


def _panel(fig) -> object:
    project = _project()
    fig.configure(id="dates", title="Dates")
    return project.add_figure(fig).panels[0], project


def test_whole_days_make_a_calendar_day_axis_of_a_date_column():
    for days in (DAYS, np.array(DAYS, dtype="datetime64[D]")):
        fig, ax = mpl_subplots()
        ax.plot(days, np.arange(20.0))
        panel, project = _panel(fig)
        assert panel.x_axis.calendar == "CalendarDay"
        dataset = project.datasets[0]
        assert dataset.dtype(panel.artists[0].x) == "date"
        assert dataset[panel.artists[0].x][0] == np.datetime64("2024-01-01")


def test_whole_months_make_a_monthly_axis_of_calendar_months():
    fig, ax = mpl_subplots()
    ax.plot(np.arange("2021-01", "2022-09", dtype="datetime64[M]"), np.arange(20.0))
    panel, project = _panel(fig)
    assert panel.x_axis.calendar == "monthOrdinal1970"
    dataset = project.datasets[0]
    assert dataset.dtype(panel.artists[0].x) == "calendarPeriod"
    assert list(dataset[panel.artists[0].x][:2]) == ["2021-01", "2021-02"]


def test_instants_still_make_a_utc_axis():
    fig, ax = mpl_subplots()
    ax.plot([dt.datetime(2024, 1, 1, hour) for hour in range(20)], np.arange(20.0))
    panel, _ = _panel(fig)
    assert panel.x_axis.kind == "timeSeries" and panel.x_axis.calendar is None


def test_one_axis_holds_one_kind_of_date():
    fig, ax = mpl_subplots()
    ax.plot(DAYS, np.arange(20.0))
    with pytest.raises(ValueError, match="cannot also draw instants"):
        ax.plot([dt.datetime(2024, 1, 1)], [1.0])


def _dated_package(tmp_path: Path):
    source = csv_dataset(
        id="dated",
        arrays={"date": array(DAYS, dtype="date"), "v": array([float(index) for index in range(20)], dtype="double")},
    )
    return read_dataset(write_dataset(source, tmp_path / "dated.ssrec"))


def test_a_packages_date_column_is_drawn_on_a_calendar_day_axis(tmp_path: Path):
    package = _dated_package(tmp_path)
    fig, ax = mpl_subplots()
    ax.plot(package["date"], package["v"])
    project = _project()
    project.add_dataset(package)
    fig.configure(id="dates", title="Dates")
    panel = project.add_figure(fig).panels[0]
    assert panel.x_axis.calendar == "CalendarDay"
    assert (panel.artists[0].data, panel.artists[0].x, panel.artists[0].array) == ("dated", "date", "v")


def test_a_packages_dates_as_months_are_the_figures_own_copy(tmp_path: Path):
    package = _dated_package(tmp_path)
    fig, ax = mpl_subplots()
    ax.plot(package["date"].astype("datetime64[M]"), package["v"])
    project = _project()
    project.add_dataset(package)
    fig.configure(id="months", title="Months")
    panel = project.add_figure(fig).panels[0]
    line = panel.artists[0]
    # The months are the script's, not a column of the package: one artist
    # draws columns of one table, so both are the figure's own copy.
    assert panel.x_axis.calendar == "monthOrdinal1970"
    assert line.data is None  # the panel's data, the figure's own dataset
    assert project.datasets[-1].id == "months-data"
    assert set(project.datasets[-1].arrays) == {line.x, line.array}


def test_utc_limits_on_a_monthly_axis_are_months_since_1970():
    from limelight.figure_render import _time_limit_coordinate

    axis = {"dataType": {"calendar": "monthOrdinal1970"}}
    assert _time_limit_coordinate("2021-01-01T00:00:00Z", axis) == 612.0
    assert _time_limit_coordinate("2021-01-16T12:00:00Z", axis) == pytest.approx(612.5)
