"""Building a figure in Python: `Panel` and `Figure`, which make pfig's model, and the `FigureContext` a
figure package's preview is drawn in. A captured matplotlib figure (`pfig.mpl`) needs neither."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Iterable, Mapping, Sequence

import pfig
import seriessource as ss
from pfig.mpl._values import axis_range, ordered, panel_axes_id, plain
from pfig.mpl.build import (
    ControlParameter,
    FigureParts,
    ViewBuilder,
    lowered,
    unique_views,
)

from .datasets import Dataset, as_dataset
from .geometry import PageGeometry
from .typography import Typography

if TYPE_CHECKING:
    from pfig.mpl import Preview

    from .project import LimelightProject


# The resolution of a figure's preview raster. One standard value, in place of
# a dpi picked ad hoc per figure; named like images.DEFAULT_MAX_WIDTH.
DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI = 150


@dataclass(frozen=True)
class FigureContext:
    """What a figure needs to render itself before there is necessarily a project to ask.

    ``page`` sizes a preview to the column it will sit in, ``typography``
    makes it look like the finished figure rather than matplotlib's defaults,
    ``preview_dpi`` is the preview raster's resolution, and
    ``draft_watermark`` stamps the preview "DRAFT".

    The watermark is on whichever way the context was made: a preview is
    never the deliverable (the real rendering is drawn from the figure's
    spec and data), whether or not a project was in hand. Turn it off with
    ``dataclasses.replace(context, draft_watermark=False)``.

    Being plain data, one context can be declared once and imported by every
    figure script of a report that wants its previews to match its page.
    """

    page: PageGeometry = PageGeometry()
    typography: Typography = Typography()
    preview_dpi: int = DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI
    draft_watermark: bool = True

    def __post_init__(self) -> None:
        if self.preview_dpi <= 0:
            raise ValueError(f"preview_dpi must be more than zero, not {self.preview_dpi}")

    @classmethod
    def from_project(cls, project: "LimelightProject") -> "FigureContext":
        """The page and typography ``project`` uses, with the default dpi and watermark."""
        return cls(page=project.page, typography=project.typography)

    def preview(self) -> "Preview":
        """How a figure package's preview is drawn in this context
        (`pfig.mpl.Preview`): to the page's printed column, in its
        typography's type (its fonts registered with matplotlib now), at
        `preview_dpi`, stamped DRAFT when `draft_watermark`. What
        `fig.write_pfig(path, preview=...)` takes."""
        from pfig.mpl import Preview

        from .figure_render import configure_figure_typography
        from .manifest import BuiltinSource, Font
        from .pdf_export import FALLBACK_PAGE_WIDTH_MM, PrintedPage
        from .typography import builtin_fonts, figure_text, register_fonts_with_matplotlib, resolve_fonts

        configure_figure_typography()
        fonts = resolve_fonts((Font(id=font_id, family=builtin_fonts()[font_id].family, source=BuiltinSource())
                               for font_id in self.typography.font_ids() if font_id in builtin_fonts()), None)
        register_fonts_with_matplotlib(fonts, self.typography)
        page = PrintedPage(
            width_mm=self.page.width_mm if self.page.width_mm is not None else FALLBACK_PAGE_WIDTH_MM,
            height_mm=self.page.height_mm,
            margin_lr_mm=self.page.margin_lr_mm,
            margin_tb_mm=self.page.margin_tb_mm,
        )
        return Preview(column_px=page.content_width_px, dpi=self.preview_dpi,
                       text=figure_text(self.typography, fonts), draft=self.draft_watermark)


Frame = tuple[float, float, float, float]
"""A panel's exact place in its figure: (left, bottom, width, height), each a
fraction of the figure, as matplotlib's `add_axes` takes them."""

# What a panel draws, in its order: pfig's artists.
Artist = pfig.Line | pfig.Scatter | pfig.Stem | pfig.TimeSeries | pfig.Image


def _with_limits(axis: pfig.Axis, limits: tuple[Any, Any] | None, name: str) -> pfig.Axis:
    if limits is None:
        return axis
    if isinstance(axis, pfig.DiscreteAxis):
        raise ValueError(f"a discrete axis takes no limits: {name}lim= is for a number line or a time axis")
    return replace(axis, limits=ordered(axis_range(name, *limits)))


@dataclass(kw_only=True)
class Panel:
    """One panel of a figure, built into pfig's `Panel`.

    `artists` are pfig's (`pfig.Line`, `pfig.Scatter`, `pfig.Stem`,
    `pfig.TimeSeries`, `pfig.Image`), drawn in the order given, or a line's
    shorthand: a column's name, or a (column, label) pair. `data` and `x`
    are the dataset and the x column for an artist that names neither (its
    `data=None`, its `x=None`), so a panel says them once.

    `x_axis` and `y_axis` are pfig's axes; a panel given no `x_axis` gets
    one from its x column when its figure is added (a time axis for moments
    and days, a number line for anything else), and one given no `y_axis` a
    number line labelled "Value". `xlim` and `ylim` show (lower, upper) on
    an axis, and `decorations` are drawn over the artists (`vline`,
    `vspan`, `shade`, `arrow`, ...).

    Panels without a `frame` are stacked top to bottom in the order they
    are given, each `height` tall relative to the others (all 1 by default);
    a `frame` places the panel exactly instead. Panels whose x axes name no
    `share_group` pan and zoom together; y axes are linked only when they
    name the same `share_group`.
    """

    artists: Sequence["str | tuple[str, str] | Artist"] = ()
    data: str | None = None
    x: str | None = None
    x_axis: pfig.Axis | None = None
    y_axis: pfig.Axis | None = None
    xlim: tuple[Any, Any] | None = None
    ylim: tuple[Any, Any] | None = None
    decorations: Sequence[Any] = ()
    title: str | None = None
    caption: str | None = None
    id: str | None = None
    height: float | None = None
    frame: "Frame | pfig.Frame | None" = None
    # False leaves the panel's legend out; unset, it has one whenever an
    # artist on it is labelled.
    legend: bool | None = None

    def bound_artists(self) -> list[Any]:
        """Its artists as pfig's, each with the panel's `data` and `x` where it names none."""
        artists = []
        for item in self.artists:
            if isinstance(item, tuple):
                item = pfig.Line(data=self.data, y=item[0], label=item[1], x=self.x or None)
            elif isinstance(item, str):
                item = pfig.Line(data=self.data, y=item, label=item, x=self.x or None)
            elif not isinstance(item, (pfig.Line, pfig.Scatter, pfig.Stem, pfig.TimeSeries, pfig.Image)):
                raise TypeError(f"a panel's artist is pfig's Line, Scatter, Stem, TimeSeries or Image (or a line's "
                                f"column name), not {type(item).__name__}")
            changes: dict[str, Any] = {}
            if item.data is None:
                changes["data"] = self.data
            if hasattr(item, "x") and item.x is None and self.x:
                changes["x"] = self.x
            artists.append(replace(item, **changes) if changes else item)
        return artists

    def build(self, panel_id: str, *, x_axis: pfig.Axis | None = None) -> pfig.Panel:
        """The panel as pfig's model, called `panel_id` unless it names its
        own `id`; `x_axis` is the one inferred for it when it gives none."""
        frame = self.frame
        if frame is not None and not isinstance(frame, pfig.Frame):
            left, bottom, width, height = (plain(item) for item in frame)
            frame = pfig.Frame(left=left, bottom=bottom, width=width, height=height)
        x = self.x_axis or x_axis or pfig.ContinuousAxis(label=self.x)
        y = self.y_axis or pfig.ContinuousAxis(label="Value")
        return pfig.Panel(
            id=self.id or panel_id, x=_with_limits(x, self.xlim, "x"), y=_with_limits(y, self.ylim, "y"),
            artists=self.bound_artists(), decorations=list(self.decorations), title=self.title,
            caption=self.caption, legend=self.legend, height=plain(self.height), frame=frame)


def _places_time(spec: ss.RecordingSpec, x: str | None, y: str) -> bool:
    """Whether column `x` of `spec` - for none, the x of the table holding
    `y` - is of moments or days: what a time axis places. False for a column
    there is not, which writing refuses."""
    try:
        if not x:
            return ss.axis_kind(spec.table_of(y)) in ("utc", "dates")
        return spec.column(x).dtype in ("datetime", "date", "calendarPeriod")
    except KeyError:
        return False


def inferred_x_axis(panel: Panel, datasets: Mapping[str, Dataset]) -> pfig.Axis:
    """The x axis of a panel given none, from what its first artist's x
    column places: a time axis for moments and days, a number line for
    anything else (elapsed time included). The column is the artist's x,
    or for none its table's x, in its dataset; a dataset not in `datasets`
    gets a number line, which writing then checks."""
    # An image is placed by its own coordinates, not a column.
    artists = [artist for artist in panel.bound_artists() if not isinstance(artist, pfig.Image)]
    if artists:
        first = artists[0]
        dataset = datasets.get(first.data) if first.data is not None else None
        if dataset is not None and _places_time(dataset.spec, getattr(first, "x", None), first.y):
            return pfig.TimeAxis(label=panel.x)
    return pfig.ContinuousAxis(label=panel.x)


def _map_with_files(figure_id: str, map_: pfig.Map | None, *, read: bool = True) -> tuple[pfig.Map | None, dict[str, bytes]]:
    """The map with each layer's `file`, a `.geojson` file on disk, named as
    a package holds it (`maps/<its name>`), and, with `read`, those files."""
    if map_ is None:
        return None, {}
    files: dict[str, bytes] = {}
    layers = []
    for layer in map_.layers:
        source = Path(layer.file)
        if source.suffix != ".geojson":
            raise ValueError(f"figure {figure_id!r}: a GeoJSON layer's file is a .geojson file, not {source.name!r}")
        path = f"maps/{source.name}"
        if read:
            content = source.read_bytes()
            if files.get(path, content) != content:
                raise ValueError(f"figure {figure_id!r}: two different layers' files are both called {source.name!r}")
            files[path] = content
        layers.append(replace(layer, file=path))
    return replace(map_, layers=layers), files


class Figure:
    """A figure written with pfig's model - panels, a table or a map, and
    forms - made without a project, as a captured figure is.

    `panels` are `Panel`s; `table` a `pfig.Table`; `map` a `pfig.Map`, each
    of whose layers names its `.geojson` file on disk (read when the figure
    is added or written, and held as `maps/<its name>`); `size` a
    `pfig.Size`; `forms` `pfig.Form`s, whose controls are made by
    `parameter.dropdown()` and `.slider()`. A figure is panels, one table or
    one map.

    `datasets` are what it draws from: datasets shared between build steps
    (an `.ssrec` path, or one read with `read_dataset`), which the figure
    refers to, and datasets of its own (`csv_dataset`, `hdf_dataset`). A
    figure step writes it as a figure package, `fig.write_pfig(path)`; a
    report adds it with `project.add_figure(fig)`, which adds its datasets
    and views too.

        summary = read_dataset("_build/data/summary.ssrec")
        fig = Figure(id="summary", title="Summary", table=pfig.Table(data=summary.id), datasets=[summary])
        fig.write_pfig("_build/figures/summary.pfig")

    `Figure.line(...)` is the figure of one panel, said on the call. What
    pfig's format refuses is refused here (ValueError).
    """

    def __init__(
        self,
        *,
        id: str,
        title: str,
        panels: Sequence[Panel] = (),
        table: pfig.Table | None = None,
        map: pfig.Map | None = None,
        caption: str | None = None,
        size: pfig.Size | None = None,
        forms: Sequence[pfig.Form] = (),
        datasets: Sequence[Any] = (),
    ) -> None:
        for panel in panels:
            if not isinstance(panel, Panel):
                raise TypeError(f"figure {id!r}: a panel is a limelight Panel, not {type(panel).__name__}")
        self.id = id
        self.title = title
        self.panels = list(panels)
        self.table = table
        self.map = map
        self.caption = caption
        self.size = size
        self.forms = list(forms)
        self.datasets = [as_dataset(dataset) for dataset in datasets]
        # The views registered with `view(...)`, in order.
        self.views: list[ViewBuilder] = []
        # What the format refuses, refused now, with the x axes as they would be.
        self.build({dataset.id: dataset for dataset in self.datasets}, read=False)

    @classmethod
    def line(
        cls,
        *,
        id: str,
        title: str,
        data: Any,
        x: str,
        artists: Sequence["str | tuple[str, str] | Artist"] = (),
        caption: str | None = None,
        x_axis: pfig.Axis | None = None,
        y_axis: pfig.Axis | None = None,
        xlim: tuple[Any, Any] | None = None,
        ylim: tuple[Any, Any] | None = None,
        decorations: Sequence[Any] = (),
        forms: Sequence[pfig.Form] = (),
        size: pfig.Size | None = None,
        datasets: Sequence[Any] = (),
    ) -> "Figure":
        """A figure of one panel, drawn from one dataset: `data` is its id, or
        the dataset itself (or its `.ssrec` path), which the figure then draws
        from. The rest are the panel's (`Panel`)."""
        named = isinstance(data, str) and not data.endswith(".ssrec")  # a dataset's id
        given = [] if named else [as_dataset(data)]
        panel = Panel(artists=list(artists), data=data if named else given[0].id, x=x, x_axis=x_axis,
                      y_axis=y_axis, xlim=xlim, ylim=ylim, decorations=list(decorations))
        return cls(id=id, title=title, panels=[panel], caption=caption, size=size, forms=forms,
                   datasets=[*given, *datasets])

    def panel_ids(self) -> list[str]:
        """The id of each panel, in order, as the figure carries it: its own,
        or one named after the figure (`<figure>-plot`, `<figure>-plot2`, ...)."""
        return [panel.id or panel_axes_id(self.id, number) for number, panel in enumerate(self.panels, start=1)]

    def view(self, id: str) -> ViewBuilder:
        """A new view of this figure, called `id`, registered on it: `.xlim()`,
        `.vline()`, `.shade()`, ... chained."""
        view = ViewBuilder(self.id, id)
        self.views.append(view)
        unique_views(self.views, self.id)
        return view

    def build(self, datasets: Mapping[str, Dataset], *,
              read: bool = True) -> tuple[pfig.Figure, dict[str, ControlParameter], dict[str, bytes]]:
        """The figure as pfig's model, with each panel's x axis inferred from
        `datasets` where it gives none; the parameters its controls and
        matches carry; and the files its map draws (read when `read`)."""
        parameters: dict[str, ControlParameter] = {}
        map_, map_files = _map_with_files(self.id, self.map, read=read)
        panels = [panel.build(panel_id, x_axis=inferred_x_axis(panel, datasets))
                  for panel, panel_id in zip(self.panels, self.panel_ids())]
        figure = pfig.Figure(id=self.id, title=self.title, caption=self.caption, size=self.size, panels=panels,
                             table=self.table, map=map_, forms=self.forms)
        figure = lowered(figure, parameters)
        try:
            pfig.validate(figure)
        except pfig.Error as error:
            raise ValueError(f"figure {self.id!r}: {error}") from None
        return figure, parameters, map_files

    def to_figure(self, known: Mapping[str, Dataset] = MappingProxyType({})) -> FigureParts:
        """The figure ready to add or write: its x axes inferred from its
        datasets and those `known` (a report's)."""
        datasets = {**known, **{dataset.id: dataset for dataset in self.datasets}}
        figure, parameters, files = self.build(datasets)
        panel_ids = [panel.id for panel in figure.panels]
        return FigureParts(
            figure=figure, views=tuple(view.build(panel_ids) for view in self.views),
            parameters=tuple(parameter.build() for parameter in parameters.values()),
            datasets=tuple(dataset for dataset in self.datasets if dataset.path is None),
            shared=tuple(dataset for dataset in self.datasets if dataset.path is not None), files=files)

    def write_pfig(self, path: str | Path, *, preview: "Preview | None" = None) -> Path:
        """Write this figure as a figure package (`.pfig` or `.pfigf`),
        replacing what is there; return `path`. As a captured figure is
        written (`pfig.mpl.write.write_pfig`).

        The package holds the figure, its views (with none, one plain view
        with the figure's id), its own datasets, and a reference to each
        shared dataset (`read_dataset`) it draws from, which the report must
        add; and the control parameters the figure brings. Its preview is
        drawn as `preview` says: `FigureContext().preview()`, the default
        page and typography, when None.
        """
        from pfig.mpl.write import write_pfig

        return write_pfig(self.to_figure(), path, preview=preview if preview is not None else FigureContext().preview())


def map_files(figures: Iterable[tuple[str, Mapping[str, bytes]]]) -> dict[str, bytes]:
    """The GeoJSON files figures' map layers draw, by their path in the
    package, from each figure's id and its files."""
    files: dict[str, bytes] = {}
    for figure_id, figure_files in figures:
        for package_path, content in figure_files.items():
            if files.get(package_path, content) != content:
                raise ValueError(
                    f"figure {figure_id!r}: two different files would be written at {package_path!r}; "
                    "give one of them another name"
                )
            files[package_path] = content
    return files


