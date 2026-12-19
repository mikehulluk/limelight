"""Stacked panels: a figure whose axesSpecs render as vertically stacked plots.

A figure is a list of panels, each said in full (a Bode plot is two); the
renderer, PDF sizing and writer must all treat that as one case of N panels.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from matplotlib.figure import Figure

from limelight import csv_dataset, Figure as BuiltFigure, hdf_dataset
from limelight.app import LimelightRuntime
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import FigureViewAction, LimelightProject


def _two_panel_package(tmp_path: Path) -> Path:
    from limelight.writer import Panel

    project = LimelightProject(title="Bode", authors=["Test"])
    project.add_dataset(csv_dataset(
        id="src",
        arrays={"f": [1.0, 10.0, 100.0], "mag": [0.0, -3.0, -20.0], "phase": [0.0, -45.0, -90.0]},
    ))
    project.add_figure(BuiltFigure(
        id="bode",
        title="Bode",
        panels=[
            Panel(artists=["mag"], data="src", x="f"),
            Panel(artists=["phase"], data="src", x="f"),
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)
    return folder


def _render(package_dir: Path, figure_id: str) -> tuple[Figure, dict]:
    from limelight.figure_render import render_figure_view

    with open_limelight(package_dir) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets())
        runtime = LimelightRuntime(package, manifest)
        figure = Figure()
        render_figure_view(runtime, figure, figure_id)
    return figure, manifest


def test_y2_renders_two_stacked_panels_sharing_x(tmp_path: Path) -> None:
    figure, manifest = _render(_two_panel_package(tmp_path), "bode")

    [figure_spec] = manifest["figures"]
    assert len(figure_spec["axesSpecs"]) == 2

    top, bottom = figure.axes
    assert top.get_position().y0 > bottom.get_position().y0
    assert bottom in top.get_shared_x_axes().get_siblings(top)
    assert top.get_title() == "Bode"
    assert bottom.get_title() == ""
    # Only the bottom panel labels the shared x axis.
    assert top.get_xlabel() == ""
    assert bottom.get_xlabel() == "f"


def test_stacked_panels_line_their_y_labels_up(tmp_path: Path) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    from limelight.writer import Panel

    project = LimelightProject(title="Wide and narrow", authors=["Test"])
    # The top panel's tick labels are far wider than the bottom's, which is
    # what pushes one y label further from its axis than the other.
    project.add_dataset(csv_dataset(
        id="src",
        arrays={"f": [1.0, 2.0, 3.0], "wide": [-123456.0, 0.0, 123456.0], "narrow": [0.0, 1.0, 2.0]},
    ))
    project.add_figure(BuiltFigure(
        id="fig",
        title="Fig",
        panels=[Panel(artists=["wide"], data="src", x="f"), Panel(artists=["narrow"], data="src", x="f")],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    figure, _ = _render(folder, "fig")
    FigureCanvasAgg(figure).draw()
    top, bottom = figure.axes
    top_x = top.yaxis.label.get_window_extent().x0
    bottom_x = bottom.yaxis.label.get_window_extent().x0
    assert abs(top_x - bottom_x) < 0.5


def _three_panel_package(tmp_path: Path) -> Path:
    from limelight.writer import AxisDataType, Panel

    project = LimelightProject(title="Three", authors=["Test"])
    project.add_dataset(csv_dataset(
        id="src",
        arrays={"t": [0.0, 1.0, 2.0], "a": [1.0, 2.0, 3.0], "b": [3.0, 2.0, 1.0], "c": [0.0, 1.0, 0.0]},
    ))
    project.add_figure(BuiltFigure(
        id="stack",
        title="Stack",
        panels=[
            Panel(artists=["a"], data="src", x="t"),
            Panel(artists=[("b", "B")], data="src", x="t", y_axis=AxisDataType.continuous(label="B value")),
            Panel(artists=[("c", "C")], data="src", x="t", id="custom-third"),
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)
    return folder


def test_panels_write_one_axes_spec_each_in_one_share_group(tmp_path: Path) -> None:
    with open_limelight(_three_panel_package(tmp_path)) as package:
        manifest = package.manifest_json()
    validate_manifest_semantics(manifest, package.datasets())

    [figure_spec] = manifest["figures"]
    axes_specs = figure_spec["axesSpecs"]
    assert [spec["id"] for spec in axes_specs] == ["stack-plot", "stack-plot2", "custom-third"]
    # None names a share group, so the renderer reads them as one stack.
    assert all("shareGroup" not in spec["xAxis"] for spec in axes_specs)
    assert axes_specs[1]["yAxis"]["label"] == "B value"
    assert [action["y"] for action in axes_specs[2]["actions"]] == ["src['c']"]


def test_three_panels_render_as_a_stack(tmp_path: Path) -> None:
    figure, _ = _render(_three_panel_package(tmp_path), "stack")

    top, middle, bottom = figure.axes
    assert top.get_position().y0 > middle.get_position().y0 > bottom.get_position().y0
    siblings = top.get_shared_x_axes().get_siblings(top)
    assert middle in siblings and bottom in siblings
    assert top.get_title() == "Stack"
    assert [axes.get_xlabel() for axes in figure.axes] == ["", "", "t"]
    assert middle.get_ylabel() == "B value"


def test_panels_render_in_the_order_they_are_given(tmp_path: Path) -> None:
    from limelight.writer import Panel

    project = LimelightProject(title="Mixed", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0], "b": [2.0, 1.0], "c": [0.0, 1.0]}))
    project.add_figure(BuiltFigure(
        id="mixed",
        title="Mixed",
        panels=[Panel(artists=[name], data="src", x="t") for name in ("a", "b", "c")],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    with open_limelight(folder) as package:
        manifest = package.manifest_json()
    [figure_spec] = manifest["figures"]
    assert [spec["actions"][0]["y"] for spec in figure_spec["axesSpecs"]] == ["src['a']", "src['b']", "src['c']"]


def test_panels_only_share_x_within_their_share_group(tmp_path: Path) -> None:
    from limelight.figure_render import render_figure_view

    with open_limelight(_three_panel_package(tmp_path)) as package:
        manifest = package.manifest_json()
        # Detach the last panel from the group the writer put it in.
        manifest["figures"][0]["axesSpecs"][2]["xAxis"]["shareGroup"] = "other"
        runtime = LimelightRuntime(package, manifest)
        figure = Figure()
        render_figure_view(runtime, figure, "stack")

    top, middle, bottom = figure.axes
    siblings = top.get_shared_x_axes().get_siblings(top)
    assert middle in siblings
    assert bottom not in siblings


def test_figure_aspect_grows_with_each_panel() -> None:
    from limelight.app import figure_aspect

    def spec(n: int) -> dict:
        return {"axesSpecs": [{} for _ in range(n)]}

    assert figure_aspect(None) == 0.58
    assert figure_aspect(spec(1)) == 0.58
    assert figure_aspect(spec(2)) == pytest.approx(1.05)
    assert figure_aspect(spec(3)) > figure_aspect(spec(2))


def _sized_package(tmp_path: Path, *, panels=None, **figure_kwargs: object) -> Path:
    from limelight.writer import Panel

    project = LimelightProject(title="Sized", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0, 2.0], "a": [1.0, 2.0, 3.0], "b": [3.0, 2.0, 1.0]}))
    if panels is None:
        panels = [Panel(artists=["a"], data="src", x="t")]
    project.add_figure(BuiltFigure(id="fig", title="Fig", panels=panels, **figure_kwargs))
    folder = tmp_path / "pkg.llf"
    project.write(folder)
    return folder


def test_height_ratios_size_the_stacked_panels(tmp_path: Path) -> None:
    from limelight.writer import Panel

    package = _sized_package(
        tmp_path,
        panels=[
            Panel(artists=["a"], data="src", x="t", height=3.0),
            Panel(artists=["b"], data="src", x="t"),
        ],
    )
    figure, manifest = _render(package, "fig")

    [figure_spec] = manifest["figures"]
    assert [spec.get("heightRatio") for spec in figure_spec["axesSpecs"]] == [3.0, None]
    assert all(spec.get("frame") is None for spec in figure_spec["axesSpecs"])
    top, bottom = figure.axes
    ratio = top.get_position().height / bottom.get_position().height
    assert ratio == pytest.approx(3.0, rel=0.05)


def test_frames_place_panels_exactly_and_side_by_side(tmp_path: Path) -> None:
    from limelight.writer import Panel

    folder = _sized_package(
        tmp_path,
        panels=[
            Panel(artists=["a"], data="src", x="t", frame=(0.1, 0.15, 0.35, 0.75)),
            Panel(artists=["b"], data="src", x="t", frame=(0.6, 0.15, 0.35, 0.75)),
        ],
    )
    figure, manifest = _render(folder, "fig")

    [figure_spec] = manifest["figures"]
    assert figure_spec["axesSpecs"][1]["frame"] == {"left": 0.6, "bottom": 0.15, "width": 0.35, "height": 0.75}
    left, right = figure.axes
    assert left.get_position().bounds == pytest.approx((0.1, 0.15, 0.35, 0.75))
    assert right.get_position().bounds == pytest.approx((0.6, 0.15, 0.35, 0.75))
    # Neither sits below the other, so both label the x-axis.
    assert [axes.get_xlabel() for axes in figure.axes] == ["t", "t"]
    # An exact layout is the author's; nothing re-fits it.
    assert figure.get_layout_engine() is None


def test_figure_size_sets_width_and_aspect(tmp_path: Path) -> None:
    from limelight.app import figure_aspect, figure_width_px
    from limelight.writer import FigureSize, ImageWidth

    folder = _sized_package(tmp_path, size=FigureSize(width=ImageWidth.percent(50), aspect=1.25))
    with open_limelight(folder) as package:
        manifest = package.manifest_json()
    validate_manifest_semantics(manifest, package.datasets())
    [figure_spec] = manifest["figures"]
    assert figure_spec["size"] == {"width": {"value": 50.0, "unit": "percent"}, "aspect": 1.25}
    assert figure_aspect(figure_spec) == 1.25
    assert figure_width_px(figure_spec, 800, 96.0) == 400

    folder = _sized_package(tmp_path / "mm", size=FigureSize(width=ImageWidth.millimetres(50.8)))
    with open_limelight(folder) as package:
        [figure_spec] = package.manifest_json()["figures"]
    assert figure_width_px(figure_spec, 800, 96.0) == 192  # 2 inches at 96 dpi
    assert figure_width_px(figure_spec, 800, 192.0) == 384  # and at a zoomed resolution
    assert figure_width_px(figure_spec, 100, 96.0) == 100  # never wider than the column
    assert figure_aspect(figure_spec) == pytest.approx(0.58)  # no aspect: from the one panel


@pytest.mark.parametrize(
    ("figure_kwargs", "message"),
    [
        ({"size": "FigureSize(width=ImageWidth.percent(120))"}, r"size\.width\.value: 120 must be at most 100"),
        ({"size": "FigureSize(aspect=0)"}, r"size\.aspect: 0 must be greater than 0"),
        ({"panels": '[Panel(artists=["a"], data="src", x="t", height=-1.0)]'}, r"panels\[0\]\.height: -1 must be greater than 0"),
        (
            {"panels": '[Panel(artists=["a"], data="src", x="t", frame=(0.5, 0.5, 0.6, 0.4))]'},
            "past the figure's right",
        ),
        (
            {"panels": '[Panel(artists=["a"], data="src", x="t", frame=(0.1, 0.1, 0.0, 0.5))]'},
            r"frame\.width: 0 must be greater than 0",
        ),
    ],
)
def test_bad_sizes_are_rejected(tmp_path: Path, figure_kwargs: dict, message: str) -> None:
    from limelight.reader import LimelightError
    from limelight.writer import FigureSize, ImageWidth, Panel

    names = {"FigureSize": FigureSize, "ImageWidth": ImageWidth, "Panel": Panel}
    kwargs = {key: (eval(value, names) if isinstance(value, str) else value) for key, value in figure_kwargs.items()}
    with open_limelight(_sized_package(tmp_path, **kwargs)) as package:
        manifest = package.manifest_json()
    with pytest.raises(LimelightError, match=message):
        validate_manifest_semantics(manifest, package.datasets())


# --- A Panel is a whole AxesSpec ------------------------------------------


def test_a_panel_carries_every_kind_of_artist_not_just_lines(tmp_path: Path) -> None:
    from limelight.writer import Panel, ScatterArtist, StemArtist

    project = LimelightProject(title="Kinds", authors=["Test"])
    project.add_dataset(csv_dataset(
        id="src",
        arrays={"t": [0.0, 1.0, 2.0], "a": [1.0, 2.0, 3.0], "b": [3.0, 2.0, 1.0], "c": [0.0, 1.0, 0.0]},
    ))
    project.add_figure(BuiltFigure(
        id="fig",
        title="Fig",
        panels=[
            Panel(artists=["a"], data="src", x="t"),
            Panel(artists=[ScatterArtist(array="b", label="B")], data="src", x="t"),
            Panel(artists=[StemArtist(array="c", label="C")], data="src", x="t"),
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    figure, manifest = _render(folder, "fig")
    validate_manifest_semantics(manifest, open_limelight(folder).datasets())

    [figure_spec] = manifest["figures"]
    scatter_panel, stem_panel = figure_spec["axesSpecs"][1:]
    assert [action["x"] for action in scatter_panel["actions"]] == ["src['t']"]
    assert [action["y"] for action in scatter_panel["actions"]] == ["src['b']"]
    assert [action["baseline"] for action in stem_panel["actions"]] == [0.0]
    # All three drew something.
    assert all(axes.collections or axes.lines for axes in figure.axes)


def test_a_panel_titles_itself_and_the_figure_titles_the_first(tmp_path: Path) -> None:
    from limelight.writer import Panel

    project = LimelightProject(title="Titled", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0], "b": [2.0, 1.0]}))
    project.add_figure(BuiltFigure(
        id="fig",
        title="Fig",
        panels=[
            Panel(artists=["a"], data="src", x="t"),
            Panel(artists=["b"], data="src", x="t", title="Below"),
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    figure, manifest = _render(folder, "fig")
    [figure_spec] = manifest["figures"]
    assert figure_spec["axesSpecs"][1]["title"] == "Below"
    top, bottom = figure.axes
    assert top.get_title() == "Fig"
    assert bottom.get_title() == "Below"


def test_a_panel_plots_another_dataset_when_it_names_one(tmp_path: Path) -> None:
    from limelight.writer import Panel

    project = LimelightProject(title="Two sources", authors=["Test"])
    project.add_dataset(csv_dataset(id="one", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0]}))
    project.add_dataset(csv_dataset(id="two", arrays={"u": [0.0, 1.0], "b": [5.0, 6.0]}))
    project.add_figure(BuiltFigure(
        id="fig",
        title="Fig",
        panels=[
            Panel(artists=["a"], data="one", x="t"),
            Panel(artists=["b"], data="two", x="u"),
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    with open_limelight(folder) as package:
        manifest = package.manifest_json()
    validate_manifest_semantics(manifest, package.datasets())

    [figure_spec] = manifest["figures"]
    [action] = figure_spec["axesSpecs"][1]["actions"]
    assert action["y"] == "two['b']" and action["xOverride"] == "two['u']"


def test_a_panel_carries_its_own_limits_and_decorators(tmp_path: Path) -> None:
    from limelight.writer import Panel, axes_action_add_rect_decorator, axes_action_set_y_limits

    project = LimelightProject(title="Marked", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0], "b": [2.0, 1.0]}))
    project.add_figure(BuiltFigure(
        id="fig",
        title="Fig",
        panels=[
            Panel(artists=["a"], data="src", x="t"),
            Panel(
                artists=["b"],
                data="src",
                x="t",
                actions=[
                    axes_action_set_y_limits(0.0, 10.0),
                    axes_action_add_rect_decorator(
                        x_lower=0.1, x_upper=0.4, y_lower=1.0, y_upper=2.0, label="Window"
                    ),
                ],
            )
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    figure, manifest = _render(folder, "fig")
    validate_manifest_semantics(manifest, open_limelight(folder).datasets())

    [figure_spec] = manifest["figures"]
    actions = figure_spec["axesSpecs"][1]["actions"]
    # The line, then the limits and the rectangle the panel itself carries.
    assert len(actions) == 3
    bottom = figure.axes[1]
    assert bottom.get_ylim() == (0.0, 10.0)
    assert bottom.patches


def test_a_panel_with_its_own_x_axis_stands_apart_from_the_stack(tmp_path: Path) -> None:
    from limelight.writer import AxisDataType, Panel

    project = LimelightProject(title="Own x", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0], "u": [5.0, 6.0], "b": [2.0, 1.0]}))
    project.add_figure(BuiltFigure(
        id="fig",
        title="Fig",
        panels=[
            Panel(artists=["a"], data="src", x="t", x_axis=AxisDataType.continuous(label="t", share_group="together")),
            Panel(
                artists=["b"],
                data="src",
                x="u",
                x_axis=AxisDataType.continuous(label="Its own x", share_group="apart"),
            ),
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    figure, manifest = _render(folder, "fig")
    validate_manifest_semantics(manifest, open_limelight(folder).datasets())

    [figure_spec] = manifest["figures"]
    top_spec, bottom_spec = figure_spec["axesSpecs"]
    assert top_spec["xAxis"]["shareGroup"] == "together"
    assert bottom_spec["xAxis"]["shareGroup"] == "apart"
    assert bottom_spec["xAxis"]["label"] == "Its own x"

    top, bottom = figure.axes
    assert bottom not in top.get_shared_x_axes().get_siblings(top)
    # Standing apart, it labels its own x, and so does the panel above it.
    assert top.get_xlabel() == "t" and bottom.get_xlabel() == "Its own x"


def test_one_line_figure_is_one_panel(tmp_path: Path) -> None:
    project = LimelightProject(title="One", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0]}))
    project.add_figure(BuiltFigure.line(id="fig", title="Fig", data="src", x="t", artists=["a"]))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    figure, manifest = _render(folder, "fig")
    [figure_spec] = manifest["figures"]
    [axes_spec] = figure_spec["axesSpecs"]
    assert axes_spec["id"] == "fig-plot"
    assert axes_spec["xAxis"]["id"] == "fig-x-axis" and axes_spec["yAxis"]["id"] == "fig-y-axis"
    [axes] = figure.axes
    assert axes.get_title() == "Fig" and axes.get_xlabel() == "t"


# --- Aiming at a panel ----------------------------------------------------


def test_a_view_action_can_aim_at_any_panel(tmp_path: Path) -> None:
    from limelight.writer import (
        Panel,
        axes_action_set_y_limits,
        figure_view_builder,
        panel_axes_id,
    )

    project = LimelightProject(title="Aim", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0], "b": [2.0, 1.0], "c": [0.0, 1.0]}))
    figure = project.add_figure(BuiltFigure(
        id="fig",
        title="Fig",
        panels=[
            Panel(artists=["a"], data="src", x="t"),
            Panel(artists=["b"], data="src", x="t"),
            Panel(artists=["c"], data="src", x="t", id="named"),
        ],
    ))
    assert figure.panel_ids() == ["fig-plot", "fig-plot2", "named"]
    assert panel_axes_id("fig") == "fig-plot" and panel_axes_id("fig", 3) == "fig-plot3"

    view = figure_view_builder("fig", id="view").ylim(0.0, 10.0, panel=2)
    view.actions.append(FigureViewAction(ref="named", action=axes_action_set_y_limits(-1.0, 1.0)))
    project.add_figure_view(view)
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    with open_limelight(folder) as package:
        manifest = package.manifest_json()
    validate_manifest_semantics(manifest, package.datasets())

    [figure_view] = manifest["figureViews"]
    assert [action["ref"] for action in figure_view["actions"]] == ["fig-plot2", "named"]

    # And the limits land on those panels when the figure is drawn.
    from limelight.figure_render import render_figure_view

    with open_limelight(folder) as package:
        runtime = LimelightRuntime(package, package.manifest_json())
        rendered = Figure()
        render_figure_view(
            runtime, rendered, "fig", figure_view_actions=manifest["figureViews"][0]["actions"]
        )
    top, middle, bottom = rendered.axes
    assert middle.get_ylim() == (0.0, 10.0)
    assert bottom.get_ylim() == (-1.0, 1.0)


def test_a_panel_can_name_its_axes(tmp_path: Path) -> None:
    from limelight.writer import AxisDataType, Panel

    project = LimelightProject(title="Named axes", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0]}))
    project.add_figure(BuiltFigure(
        id="fig",
        title="Fig",
        panels=[
            Panel(
                artists=["a"],
                data="src",
                x="t",
                x_axis=AxisDataType.continuous(label="t", id="time-axis"),
                y_axis=AxisDataType.continuous(label="A", id="value-axis"),
            )
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    with open_limelight(folder) as package:
        manifest = package.manifest_json()
    validate_manifest_semantics(manifest, package.datasets())

    [figure_spec] = manifest["figures"]
    [axes_spec] = figure_spec["axesSpecs"]
    assert axes_spec["xAxis"]["id"] == "time-axis" and axes_spec["yAxis"]["id"] == "value-axis"


@pytest.mark.parametrize("panel", [1, 2])
def test_a_view_window_on_any_linked_panel_sets_the_shared_x_axis(tmp_path: Path, panel: int) -> None:
    """Only the bottom of stacked panels labels the shared x-axis, but a view
    limiting x on any of them - the top one, as fig.view().xlim() does by
    default - is the window of all of them."""
    from limelight.figure_render import render_figure_view
    from limelight.writer import figure_view_builder

    package_dir = _two_panel_package(tmp_path)
    actions = figure_view_builder("bode").xlim(2.0, 50.0, panel=panel).actions
    project_view = LimelightProject(title="v", authors=["Test"]).add_figure_view(id="zoom", ref="bode", actions=actions)
    view_actions = [
        {"ref": action.ref, "action": {"xLower": 2.0, "xUpper": 50.0}} for action in project_view.actions
    ]
    with open_limelight(package_dir) as package:
        manifest = package.manifest_json()
        assert {spec["id"] for spec in manifest["figures"][0]["axesSpecs"]} >= {a["ref"] for a in view_actions}
        runtime = LimelightRuntime(package, manifest)
        figure = Figure()
        render_figure_view(runtime, figure, "bode", figure_view_actions=view_actions)

    for axes in figure.axes:
        assert axes.get_xlim() == pytest.approx((2.0, 50.0))


def test_a_view_window_survives_a_large_series_on_a_later_linked_panel(tmp_path: Path) -> None:
    """A large series opens on the whole range of its shared x-axis; one drawn
    on a panel after the windowed one must not undo the view's window."""
    import h5py
    import numpy as np

    from limelight.figure_render import render_figure_view
    from limelight.writer import Panel, TimeSeriesArtist, hdf_array

    h5 = tmp_path / "series.h5"
    with h5py.File(h5, "w") as handle:
        handle["/a"] = np.sin(np.arange(5000) / 100.0)
        handle["/b"] = np.cos(np.arange(5000) / 100.0)
    project = LimelightProject(title="Big", authors=["Test"])
    project.add_dataset(hdf_dataset(
        id="big", hdf5_path=h5, y_arrays=[hdf_array("a", "/a"), hdf_array("b", "/b")]
    ))
    project.add_figure(BuiltFigure(
        id="stack",
        title="Stack",
        panels=[
            Panel(artists=[TimeSeriesArtist(data="big", array="a")], data="big", x="unused"),
            Panel(artists=[TimeSeriesArtist(data="big", array="b")], data="big", x="unused"),
        ],
    ))
    package_dir = project.write(tmp_path / "pkg.llf")

    with open_limelight(package_dir) as package:
        manifest = package.manifest_json()
        top_id = manifest["figures"][0]["axesSpecs"][0]["id"]
        runtime = LimelightRuntime(package, manifest)
        figure = Figure()
        render_figure_view(
            runtime, figure, "stack", figure_view_actions=[{"ref": top_id, "action": {"xLower": 1000, "xUpper": 2000}}]
        )
        for axes in figure.axes:
            assert axes.get_xlim() == pytest.approx((1000.0, 2000.0))
            # Each series redrew for the window, not just the axis: no
            # panel is left holding the whole range behind it.
            for line in axes.lines:
                xs = np.asarray(line.get_xdata(), dtype=float)
                assert xs.size and xs.min() >= 1000.0 - 1 and xs.max() <= 2000.0 + 1


# --- a figure is one thing ---------------------------------------------------------


@pytest.mark.parametrize("content", ["panels and a table", "two tables", "nothing"])
def test_a_figure_is_panels_one_table_or_one_map(content: str) -> None:
    from limelight.writer import Panel, TableViewSpec

    table = TableViewSpec(id="t", data="src")
    figure = {
        "panels and a table": BuiltFigure(id="f", title="F", panels=[Panel(artists=["a"], data="src", x="t")],
                                          table_views=[table]),
        "two tables": BuiltFigure(id="f", title="F", table_views=[table, TableViewSpec(id="u", data="src")]),
        "nothing": BuiltFigure(id="f", title="F"),
    }[content]
    project = LimelightProject(title="T", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0]}))
    with pytest.raises(ValueError, match="a figure is one thing"):
        project.add_figure(figure)
