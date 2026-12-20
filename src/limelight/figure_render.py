"""Drawing a package's figures in its own type: the drawing itself is pfig.mpl's.

The viewer, the story's static figures and the PDF all draw through
`pfig.mpl.drawing.render_figure_view`, with the package's `LimelightRuntime`
as its `Source`; what is limelight's is the type. `configure_figure_typography`
registers the fonts limelight ships and sets matplotlib's baseline under them,
once; `static_figure_view` registers a document's own fonts before it draws a
view on a figure of its own. Nothing here imports Qt, so `LL pdf` needs no
QApplication.
"""

from __future__ import annotations

import io
from typing import Any, Sequence

import matplotlib
import pfig
from matplotlib.figure import Figure as MatplotlibFigure
from pfig.mpl.drawing import new_figure, render_figure_view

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
    figure_id: str,
    *,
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
    figure = new_figure(width, height, layout_dpi=layout_dpi)
    render_figure_view(
        runtime,
        figure,
        figure_id,
        figure_view_actions=figure_view_actions,
        parameter_values=parameter_values,
    )
    return figure


def render_figure_view_png(
    runtime: LimelightRuntime,
    figure_id: str,
    *,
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


__all__ = ["configure_figure_typography", "render_figure_view_png", "static_figure_view"]
