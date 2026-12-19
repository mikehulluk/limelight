"""Draw a package's figures with matplotlib: the one renderer.

The viewer, the story's static figures, the PDF and a builder figure's
preview all draw through `render_figure_view`. Nothing here imports Qt, so
`LL pdf` and figure packages need no QApplication. The artists' own pixels
come from `panel_render`, which capture's preview shares.
"""

from __future__ import annotations

import calendar
import io
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Sequence

import matplotlib
import numpy as np


import matplotlib.dates as mdates
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import PatchCollection
from matplotlib.figure import Figure as MatplotlibFigure
from matplotlib.patches import Polygon
from matplotlib.ticker import FixedFormatter, FixedLocator, FuncFormatter, LogLocator, MultipleLocator, NullFormatter

from . import panel_render
from . import refs
from .app import (
    CSS_PIXELS_PER_INCH,
    LimelightRuntime,
    CategoryAxis,
    CategoryError,
    _to_float,
    axis_label,
    axis_scale,
)
from .typography import (
    FigureText,
    Typography,
    register_fonts_with_matplotlib,
    default_fonts,
)
import seriessource as ss

from .datasets import column_cells, column_coordinates
from .date_axis import format_date_axis, format_month_ordinal_axis
from .reader import LimelightError
from .semantic import (
    axis_data_type_kind,
    axis_data_type_signature,
    axis_limit_shape,
    is_axis_limit_payload,
)



logger = logging.getLogger(__name__)


_figure_typography_configured = False


def configure_figure_typography() -> None:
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
    fonts = default_fonts()
    register_fonts_with_matplotlib(fonts, default_typography)
    matplotlib.rcParams.update(
        {
            "font.size": default_typography.body.size_pt,
            "font.family": "sans-serif",
            "font.sans-serif": [*default_typography.body.families(fonts), "DejaVu Sans"],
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


@dataclass
class HoverPoint:
    axes: Any
    label: str
    x: Any
    y: Any
    x_categories: CategoryAxis | None
    y_categories: CategoryAxis | None
    # "day": a date; "utc": a UTC instant (the axis is in matplotlib date
    # numbers either way); None: a plain number.
    x_time: str | None


HOVER_PIXEL_THRESHOLD_SQ = 15.0**2


def format_hover_x(x_value: float, x_categories: CategoryAxis | None, x_time: str | None) -> str:
    category = x_categories.label(x_value) if x_categories is not None else None
    if category is not None:
        return category
    if x_time == "day":
        return mdates.num2date(x_value).strftime("%Y-%m-%d")
    if x_time == "utc":
        return mdates.num2date(x_value).strftime("%Y-%m-%d %H:%M:%S UTC")
    return f"{x_value:.4g}"


def static_figure_view(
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

    configure_figure_typography()
    # The PDF renders without the app having registered the document's fonts.
    register_fonts_with_matplotlib(runtime.fonts, runtime.typography)
    figure = MatplotlibFigure(
        figsize=(max(width, 1) / layout_dpi, max(height, 1) / layout_dpi),
        dpi=layout_dpi,
        constrained_layout=True,
    )
    FigureCanvasAgg(figure)
    render_figure_view(
        runtime,
        figure,
        figure_id,
        figure_view_index=figure_view_index,
        figure_view_actions=figure_view_actions,
        parameter_values=parameter_values,
    )
    return figure


def render_figure_view_png(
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
    figure = static_figure_view(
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


def render_figure_view(
    runtime: LimelightRuntime,
    figure: MatplotlibFigure,
    figure_id: str | None,
    *,
    figure_view_index: int | None = None,
    figure_view_actions: Sequence[dict[str, Any]] = (),
    parameter_values: dict[str, Any] | None = None,
    zoom_syncs: list[Any] | None = None,
    hover_sink: list[HoverPoint] | None = None,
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
            axes.set_xlim(*x_window)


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
    style = {
        "marker": artist.get("marker"),
        "alpha": alpha,
        "edge_color": artist.get("edgeColor"),
        "edge_width": _to_float(artist.get("edgeWidth")),
    }
    default_size = _to_float(artist.get("size")) or 24.0
    collection = None
    if series.color_kind == "continuous":
        collection = panel_render.draw_scatter(
            axes, x_values, y_values, label=label, size=series.sizes or default_size, color_values=series.colors, **style
        )
        if artist.get("colorbar") is not False:
            colorbar = _add_colorbar(axes, collection)
            colorbar.set_label(series.color_label, fontproperties=text.axis_label, labelpad=text.axis_label_pad_pt)
            text.style_ticks(colorbar.ax)
    elif series.color_kind == "categorical":
        palette = matplotlib.colormaps["tab10"].colors
        categories = list(dict.fromkeys(series.colors))
        for category_index, category in enumerate(categories):
            indices = [index for index, value in enumerate(series.colors) if value == category]
            panel_render.draw_scatter(
                axes,
                [x_values[index] for index in indices],
                [y_values[index] for index in indices],
                label=str(category),
                size=[series.sizes[index] for index in indices] if series.sizes else default_size,
                color=palette[category_index % len(palette)],
                **style,
            )
    else:
        collection = panel_render.draw_scatter(
            axes, x_values, y_values, label=label, size=series.sizes or default_size,
            color=artist.get("color") or line_colors.get(y_name), **style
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
    hover_sink: list[HoverPoint] | None = None,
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
            None if _is_timeseries_artist(artist) or _is_image_artist(artist)
            else runtime.plot_series(artist, x_categories=x_categories, y_categories=y_categories)
            for artist in visible_artists
        ]
    except CategoryError as error:
        logger.warning("Figure %r panel %r not drawn: %s", figure_id, axes_spec["id"], error)
        axes.text(0.5, 0.5, str(error), ha="center", va="center", wrap=True, fontproperties=text.body)
        axes.set_axis_off()
        return [], []
    for artist, series in zip(visible_artists, all_series):
        if _is_image_artist(artist):
            artist_start_time = runtime.timing.start()
            try:
                cells = _draw_image_artist(runtime, axes, artist, text)
            except (ss.Error, ValueError, KeyError) as error:
                message = f"{artist['image']}: not drawn ({error})"
                logger.warning("Figure %r panel %r not drawn: %s", figure_id, axes_spec["id"], message)
                axes.text(0.5, 0.5, message, ha="center", va="center", wrap=True, fontproperties=text.body)
                axes.set_axis_off()
                return [], []
            runtime.timing.log(
                "plot.artist.build",
                artist_start_time,
                [("figure", figure_id), ("artist", artist.get("id") or artist["image"]), ("kind", "image"),
                 ("points", cells)],
            )
            has_data = True
            continue
        if series is None:
            artist_start_time = runtime.timing.start()
            try:
                zoom_sync = _install_timeseries_artist(runtime, axes, artist)
            except ss.NotDownloaded as error:
                # Not downloaded, and no pyramid to draw its overview from:
                # blanked, saying so; the remote-data bar downloads it.
                dataset_id = refs.parse_column_ref(artist["series"])[0]
                message = f"{dataset_id}: not downloaded - Download it from the bar above ({error})"
                logger.warning("Figure %r panel %r not drawn: %s", figure_id, axes_spec["id"], message)
                axes.text(0.5, 0.5, message, ha="center", va="center", wrap=True, fontproperties=text.body)
                axes.set_axis_off()
                return [], []
            if zoom_syncs is not None:
                zoom_syncs.append(zoom_sync)
            runtime.timing.log(
                "plot.envelope.build",
                artist_start_time,
                [
                    ("figure", figure_id),
                    ("artist", artist.get("id") or artist["series"]),
                    ("kind", "timeSeries"),
                ],
            )
            has_data = True
            continue
        if not series.points:
            continue
        artist_start_time = runtime.timing.start()
        x_values = [x for x, _ in series.points]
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
            panel_render.draw_stem(
                axes,
                x_values,
                y_values,
                label=label,
                color=artist.get("color"),
                baseline=_to_float(artist.get("baseline")) or 0.0,
                alpha=alpha,
            )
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
            artist_kind = "line"
            hover_label = series.label
        if hover_sink is not None:
            hover_sink.append(
                HoverPoint(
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
        axes.set_xlim(*x_window)
    if y_window is not None:
        axes.set_ylim(*y_window)
    # An axis said `inverted` runs the other way (set, not toggled, so a
    # shared axis drawn twice stays one way).
    if x_axis_binding.get("inverted"):
        axes.xaxis.set_inverted(True)
    if y_axis_binding.get("inverted"):
        axes.yaxis.set_inverted(True)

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
        if "longitudeLower" not in action:
            continue
        limits = action
        longitude_window = (float(limits["longitudeLower"]), float(limits["longitudeUpper"]))
        latitude_window = (float(limits["latitudeLower"]), float(limits["latitudeUpper"]))
    return longitude_window, latitude_window


def _map_action_geojson_layer(action: dict[str, Any]) -> dict[str, Any] | None:
    if "path" in action:
        return action
    return None


def _map_action_dataset_scatter(action: dict[str, Any]) -> dict[str, Any] | None:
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
    """A map scatter's points, its columns read from one table of one dataset."""
    named = {field: refs.parse_column_ref(scatter[field]) for field in ("longitude", "latitude", "sizeBy", "colorBy")
             if scatter.get(field) is not None}
    datasets = {dataset_id for dataset_id, _ in named.values()}
    if len(datasets) != 1:
        raise LimelightError(f"map scatter {scatter.get('id')!r} pairs columns of datasets {sorted(datasets)}; "
                             "the columns it draws are in one table of one dataset")
    (dataset_id,) = datasets
    columns = list(dict.fromkeys(column for _, column in named.values()))
    data = runtime.table(dataset_id, columns, what=f"map scatter {scatter.get('id')!r}: ")
    longitudes = column_coordinates(data.values[named["longitude"][1]])
    latitudes = column_coordinates(data.values[named["latitude"][1]])

    size_values: list[float | None] | None = None
    if "sizeBy" in named:
        size_values = column_coordinates(data.values[named["sizeBy"][1]])

    color_values: list[Any] | None = None
    color_kind: str | None = None
    color_label: str | None = None
    if "colorBy" in named:
        color_column = named["colorBy"][1]
        color_label = color_column
        if data.table.columns[color_column].dtype in ("integer", "natural", "double"):
            color_kind = "continuous"
            color_values = column_coordinates(data.values[color_column])
        else:
            color_kind = "categorical"
            color_values = [
                str(value) if value is not None else None
                for value in column_cells(data.values[color_column], data.table.columns[color_column])
            ]

    points = []
    sizes = [] if size_values is not None else None
    colors = [] if color_values is not None else None
    for index in range(data.rows):
        longitude = longitudes[index]
        latitude = latitudes[index]
        if longitude is not None and latitude is not None:
            points.append((longitude, latitude))
            if sizes is not None:
                sizes.append(size_values[index] or 32.0)
            if colors is not None:
                colors.append(color_values[index])
    return MapScatterSeries(points=points, sizes=sizes, colors=colors, color_kind=color_kind, color_label=color_label)


def _axes_action_plot_artist(action: Any) -> dict[str, Any] | None:
    if "y" in action or "image" in action or "series" in action:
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
        if not is_axis_limit_payload(action):
            continue
        limit = action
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
        if "arrow" in action:
            _apply_arrow_annotation(axes, action, text)
        elif "xLimit" in action and "yLimit" in action:
            _apply_rect_decorator(axes, axes_spec, action, text)
        elif "xLimit" in action:
            _apply_vspan_decorator(axes, axes_spec, action, text)
        elif "yLimit" in action:
            _apply_hspan_decorator(axes, axes_spec, action, text)


def _decorator_label(decorator: dict[str, Any]) -> str | None:
    """A span's or rect's floating label."""
    return decorator["floatingLabel"]


def _apply_vspan_decorator(axes: Any, axes_spec: dict[str, Any], vspan: dict[str, Any], text: FigureText) -> None:
    point = _axis_limit_point(vspan["xLimit"], axes_spec["xAxis"], axes_spec["yAxis"])
    if point is not None:
        limit_axis, marker_x = point
        if limit_axis != "x":
            raise TypeError(f"AxesDecoratorVSpan requires an x-axis AxisLimit: {vspan!r}")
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
        plot_window = raw_window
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
        plot_window = raw_window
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
    x_window, y_window = x_raw, y_raw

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
        xytext=_arrow_label_position(start, end, annotation.get("labelAt")),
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

    That is every timeSeries axis except monthOrdinal1970, which counts
    months: the UTC limits, a table's x on a clock or calendar
    (lightspeed.axis_x) and a date or datetime column (column_coordinates)
    all land in days since 1970, as lightspeed's series do.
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


def _time_limit_coordinate(value: Any, axis_binding: dict[str, Any]) -> float | None:
    parsed = _parse_time_limit(value)
    if parsed is None:
        return None
    if _axis_calendar(axis_binding) == "CalendarDay":
        return float(mdates.date2num(parsed.date()))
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


def _is_image_artist(artist: dict[str, Any]) -> bool:
    return refs.artist_kind(artist) == "image"


def _draw_image_artist(runtime: LimelightRuntime, axes: Any, artist: dict[str, Any], text: FigureText) -> int:
    """An image artist (pfig-format.md, 8.3), drawn by `panel_render.draw_image`,
    with its colour bar unless it says none. Returns its cell count."""
    dataset_id, name = refs.parse_column_ref(artist["image"])
    drawn = panel_render.draw_image(
        axes, runtime.dataset(dataset_id), name, colormap=artist.get("colormap"),
        vmin=_to_float(artist.get("vmin")), vmax=_to_float(artist.get("vmax")), scale=artist.get("scale"),
        interpolation=artist.get("interpolation"), aspect=artist.get("aspect"), alpha=_to_float(artist.get("alpha")),
        missing_color=artist.get("missingColor"),
    )
    if artist.get("colorbar") is not False:
        colorbar = _add_colorbar(axes, drawn.mappable)
        if drawn.category_labels is not None:
            colorbar.set_ticks(range(len(drawn.category_labels)), labels=drawn.category_labels)
        color_label = artist.get("colorLabel")
        colorbar.set_label(drawn.label if color_label is None else color_label, fontproperties=text.axis_label,
                           labelpad=text.axis_label_pad_pt)
        text.style_ticks(colorbar.ax)
    return drawn.cells


def _install_timeseries_artist(runtime: LimelightRuntime, axes: Any, artist: dict[str, Any]) -> Any:
    """A timeSeries artist: its column drawn by lightspeed (`plot_series`),
    which builds the pyramids it has none of in lightspeed's cache folder.
    Returns the `SeriesPlot`, which follows the zoom until closed."""
    import lightspeed.mpl

    dataset_id, column = refs.parse_column_ref(artist["series"])
    spec = runtime.datasets[dataset_id]
    report = runtime.cache_progress
    progress = (lambda done, total: report(dataset_id, column, done, total)) if report is not None else None
    options: dict[str, Any] = {}
    if artist.get("missingMarker") == "none":
        options["show_missing"] = False
    try:
        return lightspeed.mpl.plot_series(
            axes,
            spec,
            column,
            target_buckets=artist.get("targetBuckets"),
            color=artist.get("color"),
            fill_color=artist.get("fillColor"),
            fill_alpha=artist.get("fillAlpha"),
            indicator=runtime.debug_ui,
            indicator_font=runtime.figure_text().badge,
            timing=runtime.timing,
            progress=progress,
            **options,
        )
    except ss.NotDownloaded:
        raise
    except (ss.Error, lightspeed.InvalidSeriesError) as error:
        # Shown in the figure's place: say which dataset.
        raise LimelightError(f"{dataset_id}: {error}") from error


_DEFAULT_DECORATOR_COLOR = "#1f5f73"


def _arrow_label_position(
    start: tuple[float, float],
    end: tuple[float, float],
    label_at: str | None,
) -> tuple[float, float]:
    """Where an arrow's label is: its start, or halfway along (`labelAt`)."""
    if label_at == "middle":
        return ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
    return start


def _point_label_offset(annotation: dict[str, Any]) -> tuple[float, float]:
    dx = annotation.get("labelOffsetDx")
    dy = annotation.get("labelOffsetDy")
    return (dx if dx is not None else 8.0, dy if dy is not None else 8.0)
