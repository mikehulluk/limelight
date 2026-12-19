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
import pfig


import matplotlib.dates as mdates
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import PatchCollection
from matplotlib.figure import Figure as MatplotlibFigure
from matplotlib.patches import Patch, Polygon
from matplotlib.ticker import FixedFormatter, FixedLocator, FuncFormatter, LogLocator, MultipleLocator, NullFormatter

from . import panel_render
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
from .errors import LimelightError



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
    figure_view_actions: Sequence[pfig.Action],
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
    figure_view_actions: Sequence[pfig.Action] = (),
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
    figure_view_actions: Sequence[pfig.Action] = (),
    parameter_values: dict[str, Any] | None = None,
    zoom_syncs: list[Any] | None = None,
    hover_sink: list[HoverPoint] | None = None,
) -> None:
    """Draws figure `figure_id` (pfig's model, `runtime.figures`) on
    `figure`, with the actions of the view it is shown in
    (`figure_view_actions`, pfig's `SetLimits` and `AddDecoration`)."""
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

    package = runtime.figures.get(figure_id)
    if package is None:
        axes = figure.add_subplot(111)
        axes.text(0.5, 0.5, f"Unknown figure: {figure_id}", ha="center", va="center", fontproperties=text.body)
        axes.set_axis_off()
        return
    model = package.figure

    if model.map is not None:
        axes = figure.add_subplot(111)
        _draw_map_contents(runtime, axes, figure_id, model.map, figure_view_index=figure_view_index)
        return

    specs = model.panels
    if not specs:
        raise TypeError(f"figure {figure_id!r} has no panels")
    panels = _add_panels(figure, specs)
    _share_x_axes(panels, specs)
    _share_y_axes(panels, specs)
    labels_x = _panels_labelling_x(panels, specs)
    # Panels sharing an x-axis share its tick labels, so they share its
    # categories too: a category has one place whichever panel draws it.
    x_categories_by_group: dict[Any, CategoryAxis | None] = {}
    for spec in specs:
        group = _x_share_group(spec)
        if group not in x_categories_by_group:
            x_categories_by_group[group] = CategoryAxis.for_axis(spec.x)

    for index, (axes, spec) in enumerate(zip(panels, specs)):
        _draw_plot_contents(
            runtime,
            axes,
            figure_id,
            spec,
            figure_view_index=figure_view_index,
            figure_view_actions=actions_for_panel(figure_view_actions, spec.id),
            parameter_values=parameter_values,
            zoom_syncs=zoom_syncs,
            show_title=index == 0,
            show_x_axis=index in labels_x,
            hover_sink=hover_sink,
            x_categories=x_categories_by_group[_x_share_group(spec)],
        )
    _reapply_x_windows(panels, specs, figure_view_actions)
    # Stacked panels' y labels sit at one x whatever width their tick labels
    # take, so the column reads as one. A placed panel is where its frame put it.
    figure.align_ylabels([axes for axes in panels if axes.get_subplotspec() is not None])


def _reapply_x_windows(
    panels: Sequence[Any], specs: Sequence[pfig.Panel], figure_view_actions: Sequence[pfig.Action]
) -> None:
    """Sets each panel's x window again, once every panel is drawn.

    A large series opens on the whole range of every series on its shared
    x-axis, so a panel drawn after the one a window was set on would undo
    it. Setting it again last makes it the window of the linked panels,
    and the series redraw for it.
    """
    for axes, spec in zip(panels, specs):
        x_window, _ = panel_windows(spec, actions_for_panel(figure_view_actions, spec.id))
        if x_window is not None:
            axes.set_xlim(*x_window)


def _add_panels(figure: MatplotlibFigure, specs: Sequence[pfig.Panel]) -> list[Any]:
    """One Axes per panel, placed as the panel asks.

    Panels without a `frame` are stacked top to bottom, each `height`
    tall relative to the others, and the figure's layout engine fits their
    margins to their labels. A panel with a `frame` is placed exactly there,
    as matplotlib's `add_axes` does, and the layout engine leaves it alone;
    when every panel is placed that way there is nothing for it to do.
    """
    panels: list[Any] = [None] * len(specs)
    stacked = [index for index, spec in enumerate(specs) if spec.frame is None]
    if stacked:
        ratios = [float(specs[index].height or 1.0) for index in stacked]
        grid = figure.add_gridspec(len(stacked), 1, height_ratios=ratios)
        for row, index in enumerate(stacked):
            panels[index] = figure.add_subplot(grid[row, 0])
    else:
        figure.set_layout_engine("none")
    for index, spec in enumerate(specs):
        frame = spec.frame
        if frame is not None:
            panels[index] = figure.add_axes((frame.left, frame.bottom, frame.width, frame.height))
    return panels


def _panels_labelling_x(panels: Sequence[Any], specs: Sequence[pfig.Panel]) -> set[int]:
    """Which panels label their x-axis: those with no panel of their share group below them.

    Panels sharing an x-axis read as one column, so only the lowest labels
    it; a panel sharing with nothing labels its own.
    """
    bottoms = [axes.get_position().y0 for axes in panels]
    groups = [_x_share_group(spec) for spec in specs]
    labelling: set[int] = set()
    for index, group in enumerate(groups):
        siblings = [other for other in range(len(panels)) if other != index and groups[other] == group]
        # Ungrouped panels are still linked together by _share_x_axes.
        if not any(bottoms[other] < bottoms[index] - 1e-9 for other in siblings):
            labelling.add(index)
    return labelling


def _x_share_group(spec: pfig.Panel) -> Any:
    """The group of panels whose x-axes are linked: the x axis's share group.

    Panels with no share group are linked to each other, except that a
    discrete x-axis links only with one of the same categories: linked
    panels share their tick labels, which would otherwise name one panel's
    categories under another's points.
    """
    group = spec.x.share_group
    if group is None and isinstance(spec.x, pfig.DiscreteAxis):
        return ("discrete", spec.x.categories)
    return group


def _share_x_axes(panels: Sequence[Any], specs: Sequence[pfig.Panel]) -> None:
    """Links the x-axes of panels whose x axes name the same share group.

    Panels with no share group are still linked to each other: a stack of
    panels reads as one figure. See _x_share_group.
    """
    leaders: dict[Any, Any] = {}
    for axes, spec in zip(panels, specs):
        group = _x_share_group(spec)
        leader = leaders.get(group)
        if leader is None:
            leaders[group] = axes
        else:
            axes.sharex(leader)


def _share_y_axes(panels: Sequence[Any], specs: Sequence[pfig.Panel]) -> None:
    """Links the y-axes of panels whose y axes name the same share group.

    Unlike x, a y-axis with no share group is linked to nothing: stacked
    panels usually plot different quantities, each on its own scale.
    """
    leaders: dict[Any, Any] = {}
    for axes, spec in zip(panels, specs):
        group = spec.y.share_group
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
    artist: pfig.Scatter,
    series: Any,
    x_values: list[float],
    y_values: list[float],
    label: str,
    line_colors: dict[tuple[str, str], str],
    text: FigureText,
) -> None:
    style = {
        "marker": artist.marker,
        "alpha": artist.alpha,
        "edge_color": artist.edge_color,
        "edge_width": artist.edge_width,
    }
    default_size = artist.size or 24.0
    collection = None
    if series.color_kind == "continuous":
        collection = panel_render.draw_scatter(
            axes, x_values, y_values, label=label, size=series.sizes or default_size, color_values=series.colors, **style
        )
        if artist.colorbar is not False:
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
            color=artist.color or line_colors.get((artist.data, artist.y)), **style
        )
    if collection is not None and artist.size_by is not None:
        handles, size_labels = collection.legend_elements(prop="sizes", num=4)
        size_legend = text.add_legend(axes, handles, size_labels, title=series.size_label, loc="lower right")
        axes.add_artist(size_legend)


def _not_drawn(axes: Any, figure_id: str, spec: pfig.Panel, message: str, text: FigureText) -> tuple[list[Any], list[str]]:
    """The panel left saying why it is not drawn."""
    logger.warning("Figure %r panel %r not drawn: %s", figure_id, spec.id, message)
    axes.text(0.5, 0.5, message, ha="center", va="center", wrap=True, fontproperties=text.body)
    axes.set_axis_off()
    return [], []


def _draw_plot_contents(
    runtime: LimelightRuntime,
    axes: Any,
    figure_id: str,
    spec: pfig.Panel,
    *,
    figure_view_index: int | None = None,
    figure_view_actions: Sequence[pfig.Action] = (),
    parameter_values: dict[str, Any] | None = None,
    zoom_syncs: list[Any] | None = None,
    show_title: bool = True,
    show_x_axis: bool = True,
    hover_sink: list[HoverPoint] | None = None,
    x_categories: CategoryAxis | None = None,
) -> tuple[list[Any], list[str]]:
    """Draws one panel, with the view's actions on it (`figure_view_actions`).
    `x_categories` is the discrete x-axis's categories when the panel shares
    them with others; left out, a discrete x-axis gets its own."""
    active_parameter_values = runtime.control_parameter_values if parameter_values is None else parameter_values
    text = runtime.figure_text()
    x_axis, y_axis = spec.x, spec.y
    if axis_scale(x_axis) == "log":
        axes.set_xscale("log")
        _label_log_axis(axes.xaxis)
    if axis_scale(y_axis) == "log":
        axes.set_yscale("log")
        _label_log_axis(axes.yaxis)
    x_window, y_window = panel_windows(spec, figure_view_actions)
    has_data = False
    line_colors: dict[tuple[str, str], str] = {}
    # Shared by the axes' artists, so each category has one place on a discrete axis:
    if x_categories is None:
        x_categories = CategoryAxis.for_axis(x_axis)
    y_categories = CategoryAxis.for_axis(y_axis)
    visible_artists = [artist for artist in spec.artists if artist_visible(artist, active_parameter_values)]
    # Every artist's points before any is drawn, so a value outside a
    # discrete axis's categories leaves the panel saying so, not half drawn:
    try:
        all_series = [
            None if isinstance(artist, (pfig.TimeSeries, pfig.Image))
            else runtime.plot_series(artist, x_categories=x_categories, y_categories=y_categories)
            for artist in visible_artists
        ]
    except CategoryError as error:
        return _not_drawn(axes, figure_id, spec, str(error), text)
    for artist, series in zip(visible_artists, all_series):
        if isinstance(artist, pfig.Image):
            artist_start_time = runtime.timing.start()
            try:
                cells = _draw_image_artist(runtime, axes, artist, text)
            except (ss.Error, ValueError, KeyError) as error:
                return _not_drawn(axes, figure_id, spec, f"{column_ref(artist.data, artist.image)}: not drawn ({error})",
                                  text)
            runtime.timing.log(
                "plot.artist.build",
                artist_start_time,
                [("figure", figure_id), ("artist", column_ref(artist.data, artist.image)), ("kind", "image"),
                 ("points", cells)],
            )
            has_data = True
            continue
        if isinstance(artist, pfig.TimeSeries):
            artist_start_time = runtime.timing.start()
            try:
                zoom_sync = _install_timeseries_artist(runtime, axes, artist)
            except ss.NotDownloaded as error:
                # Not downloaded, and no pyramid to draw its overview from:
                # blanked, saying so; the remote-data bar downloads it.
                message = f"{artist.data}: not downloaded - Download it from the bar above ({error})"
                return _not_drawn(axes, figure_id, spec, message, text)
            if zoom_syncs is not None:
                zoom_syncs.append(zoom_sync)
            runtime.timing.log(
                "plot.envelope.build",
                artist_start_time,
                [
                    ("figure", figure_id),
                    ("artist", column_ref(artist.data, artist.y)),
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
        if isinstance(artist, pfig.Scatter):
            label = artist.label or "_nolegend_"
            _draw_scatter_artist(axes, artist, series, x_values, y_values, label, line_colors, text)
            hover_label = label
        elif isinstance(artist, pfig.Stem):
            label = artist.label or "_nolegend_"
            panel_render.draw_stem(
                axes,
                x_values,
                y_values,
                label=label,
                color=artist.color,
                baseline=artist.baseline or 0.0,
                alpha=None,
            )
            hover_label = label
        else:
            fill = artist.fill
            line = panel_render.draw_line(
                axes,
                x_values,
                y_values,
                label=series.label,
                color=artist.color,
                linestyle=artist.line_style,
                linewidth=artist.line_width,
                draw_style=artist.draw_style,
                marker=artist.marker,
                alpha=artist.alpha,
                fill_color=None if fill is None else fill.color,
                fill_alpha=None if fill is None else fill.alpha,
                fill_baseline=(None if fill is None else fill.baseline) or 0.0,
            )
            line_colors[(artist.data, artist.y)] = line.get_color()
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
                    x_time=_hover_x_time(x_axis),
                )
            )
        runtime.timing.log(
            "plot.artist.build",
            artist_start_time,
            [
                ("figure", figure_id),
                ("artist", column_ref(artist.data, artist.y)),
                ("kind", artist.KIND),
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
    if x_axis.inverted:
        axes.xaxis.set_inverted(True)
    if y_axis.inverted:
        axes.yaxis.set_inverted(True)

    _apply_decorations(axes, spec, panel_decorations(spec, figure_view_actions), text)
    text.set_ylabel(axes, axis_label(y_axis))
    axes.grid(True, color="#dddddd", linewidth=0.8)
    text.style_ticks(axes)
    # A panel titles itself when it says so; otherwise the figure's title
    # sits over the first panel, which is the whole title of a one-plot figure.
    if spec.title:
        text.set_title(axes, spec.title)
    elif show_title:
        text.set_title(axes, runtime.figures[figure_id].figure.title)
    if show_x_axis:
        text.set_xlabel(axes, axis_label(x_axis))
        _format_axis(axes, x_axis, "x")
    else:
        axes.tick_params(axis="x", labelbottom=False)
    handles, labels = _legend_entries(axes)
    if handles and spec.legend is not False:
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
    map_spec: pfig.Map,
    *,
    figure_view_index: int | None = None,
) -> None:
    has_data = False
    text = runtime.figure_text()
    # The GeoJSON layers under the points, as the format draws them; a
    # labelled one is in the legend, first, by a patch of its colours.
    layer_handles = []
    for layer in map_spec.layers:
        handle = _draw_geojson_layer(runtime, axes, layer)
        if handle is not None:
            layer_handles.append(handle)
        has_data = True
    for points in map_spec.points:
        map_series = _map_scatter_points(runtime, points)
        if not map_series.points:
            continue
        _draw_map_scatter(axes, points, map_series, text)
        has_data = True

    if not has_data:
        axes.text(0.5, 0.5, "No plottable map data", ha="center", va="center", fontproperties=text.body)
        axes.set_axis_off()
        return

    limits = map_spec.limits
    if limits is not None:
        axes.set_xlim(float(limits.longitude_lower), float(limits.longitude_upper))
        axes.set_ylim(float(limits.latitude_lower), float(limits.latitude_upper))
    text.set_title(axes, runtime.figures[figure_id].figure.title)
    text.set_xlabel(axes, "Longitude")
    text.set_ylabel(axes, "Latitude")
    text.style_ticks(axes)
    axes.set_aspect("equal", adjustable="box")
    axes.grid(True, color="#dddddd", linewidth=0.6)
    handles, labels = axes.get_legend_handles_labels()
    handles = [*layer_handles, *handles]
    if handles:
        text.add_legend(axes, handles, [*(handle.get_label() for handle in layer_handles), *labels], loc="best")


def _draw_map_scatter(axes: Any, points: pfig.MapPoints, series: "MapScatterSeries", text: FigureText) -> None:
    longitudes = [longitude for longitude, _ in series.points]
    latitudes = [latitude for _, latitude in series.points]
    label = points.label or "_nolegend_"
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
        categories = list(dict.fromkeys(series.colors))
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


# A GeoJSON layer's look where it says none.
GEOJSON_FILL = "#eeeeee"
GEOJSON_STROKE = "#888888"
GEOJSON_ALPHA = 0.75
GEOJSON_LINE_WIDTH = 0.7


def _draw_geojson_layer(runtime: LimelightRuntime, axes: Any, layer: pfig.GeoJsonLayer) -> Patch | None:
    """Draw the layer's shapes; return, for a labelled layer with any, the
    legend's handle for it (matplotlib makes none for a PatchCollection)."""
    geojson = json.loads(runtime.package.read_text(layer.file))
    patches = []
    for ring in _geojson_polygon_rings(geojson):
        if len(ring) >= 3:
            patches.append(Polygon(ring, closed=True))
    if not patches:
        return None
    look = {
        "facecolor": layer.fill or GEOJSON_FILL,
        "edgecolor": layer.stroke or GEOJSON_STROKE,
        "linewidth": GEOJSON_LINE_WIDTH,
        "alpha": layer.alpha if layer.alpha is not None else GEOJSON_ALPHA,
    }
    axes.add_collection(PatchCollection(patches, **look, zorder=1, label="_nolegend_"))
    axes.autoscale_view()
    return Patch(**look, label=layer.label) if layer.label else None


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



def _map_scatter_points(runtime: LimelightRuntime, points: pfig.MapPoints) -> MapScatterSeries:
    """A map's points, their columns read from one table of one dataset."""
    named = {field: column for field, column in (("longitude", points.longitude), ("latitude", points.latitude),
                                                 ("sizeBy", points.size_by), ("colorBy", points.color_by))
             if column is not None}
    columns = list(dict.fromkeys(named.values()))
    data = runtime.table(points.data, columns, what=f"map points of {points.data!r}: ")
    longitudes = column_coordinates(data.values[named["longitude"]])
    latitudes = column_coordinates(data.values[named["latitude"]])

    size_values: list[float | None] | None = None
    if "sizeBy" in named:
        size_values = column_coordinates(data.values[named["sizeBy"]])

    color_values: list[Any] | None = None
    color_kind: str | None = None
    color_label: str | None = None
    if "colorBy" in named:
        color_column = named["colorBy"]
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

    found = []
    sizes = [] if size_values is not None else None
    colors = [] if color_values is not None else None
    for index in range(data.rows):
        longitude = longitudes[index]
        latitude = latitudes[index]
        if longitude is not None and latitude is not None:
            found.append((longitude, latitude))
            if sizes is not None:
                sizes.append(size_values[index] or 32.0)
            if colors is not None:
                colors.append(color_values[index])
    return MapScatterSeries(points=found, sizes=sizes, colors=colors, color_kind=color_kind, color_label=color_label)


def column_ref(data: str, column: str) -> str:
    """A column of a dataset as logs and messages name it: `data['column']`."""
    return f"{data}['{column}']"


def actions_for_panel(actions: Sequence[pfig.Action], panel_id: str) -> tuple[pfig.Action, ...]:
    """The actions of a view that are on one panel."""
    return tuple(action for action in actions if action.panel == panel_id)


def panel_windows(
    spec: pfig.Panel, actions: Sequence[pfig.Action] = ()
) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
    """What a panel shows of x and y: its axes' limits, or the last a view
    sets (`actions`, on this panel), low to high; None where neither says,
    or the bounds are equal."""
    limits = {"x": getattr(spec.x, "limits", None), "y": getattr(spec.y, "limits", None)}
    for action in actions:
        if isinstance(action, pfig.SetLimits):
            limits[action.axis] = action.range
    return range_window(limits["x"], spec.x), range_window(limits["y"], spec.y)


def _range_bounds(range_: pfig.Range, axis: pfig.Axis) -> tuple[float | None, float | None]:
    """A range's bounds as coordinates of `axis`."""
    if isinstance(range_, pfig.NumberRange):
        return float(range_.lower), float(range_.upper)
    return _time_limit_coordinate(range_.start, axis), _time_limit_coordinate(range_.end, axis)


def range_window(range_: pfig.Range | None, axis: pfig.Axis) -> tuple[float, float] | None:
    """A range on `axis`, low to high; None for none, or a range of no width."""
    if range_ is None:
        return None
    lower, upper = _range_bounds(range_, axis)
    if lower is None or upper is None or lower == upper:
        return None
    return (min(lower, upper), max(lower, upper))


def _range_point(range_: pfig.Range, axis: pfig.Axis) -> float | None:
    """The one coordinate of a range whose bounds are equal (a span drawn as
    a line); None for a range with width."""
    lower, upper = _range_bounds(range_, axis)
    if lower is not None and lower == upper:
        return lower
    return None


def artist_visible(artist: pfig.Artist, parameter_values: dict[str, Any]) -> bool:
    """Whether an artist is drawn while the parameters have these values (its `visibleWhen`)."""
    condition = artist.visible_when
    return condition is None or parameter_values.get(condition.parameter) == condition.equals


def panel_decorations(spec: pfig.Panel, actions: Sequence[pfig.Action] = ()) -> tuple[pfig.Decoration, ...]:
    """A panel's decorations, then those a view adds to it, in order."""
    return (*spec.decorations, *(action.decoration for action in actions if isinstance(action, pfig.AddDecoration)))


def _apply_decorations(axes: Any, spec: pfig.Panel, decorations: Sequence[pfig.Decoration], text: FigureText) -> None:
    for decoration in decorations:
        if isinstance(decoration, pfig.Arrow):
            _apply_arrow_annotation(axes, decoration, text)
        elif isinstance(decoration, pfig.Rect):
            _apply_rect_decorator(axes, spec, decoration, text)
        elif isinstance(decoration, pfig.XSpan):
            _apply_span_decorator(axes, decoration, spec.x, panel_render.draw_vspan_decorator, text)
        else:
            _apply_span_decorator(axes, decoration, spec.y, panel_render.draw_hspan_decorator, text)


def _apply_span_decorator(axes: Any, span: pfig.XSpan | pfig.YSpan, axis: pfig.Axis, draw: Any, text: FigureText) -> None:
    """A band over a span's range, or a line where its bounds are equal."""
    point = _range_point(span.range, axis)
    if point is not None:
        draw(axes, (point, point), color=span.color, alpha=span.alpha, linewidth=span.line_width, label=span.label,
             label_font=text.annotation)
        return
    window = range_window(span.range, axis)
    if window is not None:
        draw(axes, window, color=span.color, alpha=span.alpha, label=span.label, label_font=text.annotation)


def _apply_rect_decorator(axes: Any, spec: pfig.Panel, rect: pfig.Rect, text: FigureText) -> None:
    """Shade the box between the rect's x and y ranges, without moving the axes.

    The box is added as a plain artist rather than a patch so that it does not
    take part in autoscaling: a decorator marks out a region of the data, and
    the data decides what the axes show, as with a span.
    """

    x_window = range_window(rect.x_range, spec.x)
    y_window = range_window(rect.y_range, spec.y)
    if x_window is None or y_window is None:
        return
    panel_render.draw_rect_decorator(
        axes,
        x_window,
        y_window,
        color=rect.color,
        alpha=rect.alpha,
        label=rect.label,
        label_font=text.annotation,
    )


def _apply_arrow_annotation(axes: Any, arrow: pfig.Arrow, text: FigureText) -> None:
    start = (float(arrow.start[0]), float(arrow.start[1]))
    end = (float(arrow.end[0]), float(arrow.end[1]))
    label = arrow.label or ""
    color = arrow.color or _DEFAULT_DECORATOR_COLOR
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
                xytext=tuple(arrow.label_offset) if arrow.label_offset is not None else (8.0, 8.0),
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
        xytext=_arrow_label_position(start, end, arrow.label_at),
        textcoords="data",
        arrowprops={"arrowstyle": "->", "color": color, "linewidth": 1.8},
        color=color,
        fontproperties=text.annotation,
        ha="center",
        va="center",
        annotation_clip=True,
    )


def _format_axis(axes: Any, axis: pfig.Axis, orientation: str) -> None:
    if orientation == "x" and _axis_calendar(axis) == "month":
        _format_month_ordinal_axis(axes)
    if orientation == "x" and _axis_is_utc(axis):
        _format_matplotlib_date_axis(axes)


def _axis_is_utc(axis: pfig.Axis) -> bool:
    """A time axis whose coordinates are matplotlib date numbers.

    That is every time axis except a monthly one, which counts months: the
    UTC limits, a table's x on a clock or calendar (lightspeed.axis_x) and a
    date or datetime column (column_coordinates) all land in days since
    1970, as lightspeed's series do.
    """
    return isinstance(axis, pfig.TimeAxis) and axis.calendar != "month"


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


def _hover_x_time(axis: pfig.Axis) -> str | None:
    if _axis_calendar(axis) == "day":
        return "day"
    if _axis_is_utc(axis):
        return "utc"
    return None


def _axis_calendar(axis: pfig.Axis) -> str | None:
    """A time axis's calendar ("day", "month"; None for instants, and for any other axis)."""
    if not isinstance(axis, pfig.TimeAxis) or axis.calendar == "instant":
        return None
    return axis.calendar


def _time_limit_coordinate(value: Any, axis: pfig.Axis) -> float | None:
    parsed = _parse_time_limit(value)
    if parsed is None:
        return None
    calendar_name = _axis_calendar(axis)
    if calendar_name == "day":
        return float(mdates.date2num(parsed.date()))
    if calendar_name == "month":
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


def _draw_image_artist(runtime: LimelightRuntime, axes: Any, artist: pfig.Image, text: FigureText) -> int:
    """An image artist (pfig-format.md, 8.3), drawn by `panel_render.draw_image`,
    with its colour bar unless it says none. Returns its cell count."""
    drawn = panel_render.draw_image(
        axes, runtime.dataset(artist.data), artist.image, colormap=artist.colormap,
        vmin=artist.vmin, vmax=artist.vmax, scale=artist.scale,
        interpolation=artist.interpolation, aspect=artist.aspect, alpha=artist.alpha,
        missing_color=artist.missing_color,
    )
    if artist.colorbar is not False:
        colorbar = _add_colorbar(axes, drawn.mappable)
        if drawn.category_labels is not None:
            colorbar.set_ticks(range(len(drawn.category_labels)), labels=drawn.category_labels)
        colorbar.set_label(drawn.label if artist.color_label is None else artist.color_label,
                           fontproperties=text.axis_label, labelpad=text.axis_label_pad_pt)
        text.style_ticks(colorbar.ax)
    return drawn.cells


def _install_timeseries_artist(runtime: LimelightRuntime, axes: Any, artist: pfig.TimeSeries) -> Any:
    """A timeSeries artist: its column drawn by lightspeed (`plot_series`),
    which builds the pyramids it has none of in lightspeed's cache folder.
    Returns the `SeriesPlot`, which follows the zoom until closed."""
    import lightspeed.mpl

    dataset_id, column = artist.data, artist.y
    spec = runtime.datasets[dataset_id]
    report = runtime.cache_progress
    progress = (lambda done, total: report(dataset_id, column, done, total)) if report is not None else None
    options: dict[str, Any] = {}
    if artist.missing_marker == "none":
        options["show_missing"] = False
    try:
        return lightspeed.mpl.plot_series(
            axes,
            spec,
            column,
            target_buckets=artist.target_buckets,
            color=artist.color,
            fill_color=artist.fill_color,
            fill_alpha=artist.fill_alpha,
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
