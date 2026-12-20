"""Drawing a package's figures in its own type: the drawing itself is figo.mpl's.

The viewer, the story's static figures and the PDF all draw through
`figo.mpl.drawing.render_figure_view`, with the package's `LimelightRuntime`
as its `Source`; what is limelight's is the type. `configure_figure_typography`
registers the fonts limelight ships and sets matplotlib's baseline under them,
once; `static_figure_view` registers a document's own fonts before it draws a
view (by its id) on a figure of its own. Nothing here imports Qt, so `LL pdf` needs no
QApplication.
"""

from __future__ import annotations

import io
from typing import Any

import matplotlib
from matplotlib.figure import Figure as MatplotlibFigure
from figo.mpl.drawing import new_figure, render_figure_view

from .runtime import CSS_PIXELS_PER_INCH, LimelightRuntime
from .typography import Typography, default_fonts, register_fonts_with_matplotlib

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


def static_figure_view(
    runtime: LimelightRuntime,
    *,
    figure: str | None = None,
    view: str | None = None,
    parameter_values: dict[str, Any] | None,
    width: int,
    height: int,
    layout_dpi: float,
) -> MatplotlibFigure:
    """A view of a figure, by id (``view``), or a figure as written, by id
    (``figure``), drawn on a figure of its own, ``width`` by ``height``
    pixels at ``layout_dpi``. Give exactly one: figo.mpl looks the view up
    in ``runtime.views``. ``parameter_values`` are the control parameters'
    values it is drawn with (the runtime's current ones when None); a view
    fixes none."""

    configure_figure_typography()
    # The PDF renders without the app having registered the document's fonts.
    register_fonts_with_matplotlib(runtime.fonts, runtime.typography)
    drawing = new_figure(width, height, layout_dpi=layout_dpi)
    render_figure_view(runtime, drawing, figure=figure, view=view, parameter_values=parameter_values)
    return drawing


def render_figure_view_png(
    runtime: LimelightRuntime,
    *,
    figure: str | None = None,
    view: str | None = None,
    parameter_values: dict[str, Any] | None = None,
    width: int,
    height: int,
    layout_dpi: float = CSS_PIXELS_PER_INCH,
    dpi: int | None = None,
) -> bytes:
    """Draw a view (``view``) or a figure as written (``figure``), ``width``
    by ``height`` pixels, to PNG, as `static_figure_view` draws it.

    ``layout_dpi`` is what a point comes out as: at CSS_PIXELS_PER_INCH the
    labels are the story's text size, and a zoomed story passes a zoomed
    resolution so its figures zoom with it, the same figure seen closer. A
    higher output ``dpi`` only adds pixels.
    """

    start_time = runtime.timing.start()
    output_dpi = layout_dpi if dpi is None else dpi
    drawing = static_figure_view(
        runtime,
        figure=figure,
        view=view,
        parameter_values=parameter_values,
        width=width,
        height=height,
        layout_dpi=layout_dpi,
    )

    buffer = io.BytesIO()
    drawing.savefig(buffer, format="png", dpi=output_dpi)
    runtime.timing.log(
        "story.static_figure_view.render",
        start_time,
        [
            ("view" if view is not None else "figure", view if view is not None else figure),
            ("width", width),
            ("height", height),
            ("dpi", output_dpi),
        ],
    )
    return buffer.getvalue()


__all__ = ["configure_figure_typography", "render_figure_view_png", "static_figure_view"]
