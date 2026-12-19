"""A manifest's figure as pfig's model: the one way limelight says what a
figure is in the `.pfig` format (pfig/doc/pfig-format.md, version 3).

A project's figures are still Dhall (language-reference/), read as the
JSON `dhall-to-json` gives (`dhall_subset`). `to_pfig` turns one figure of
that JSON, with its views and the control parameters it uses, into a
`pfig.FigurePackage`. Writing a figure package goes through it (the
writer's `FigureSpec` is rendered and read back, then converted), and so
does checking a project's figures against their data (`semantic.py` runs
`pfig.check` on what it returns): the format's rules are pfig's, said once.

Two modes. `strict` (writing a package) refuses what the format cannot
hold: a GeoJSON map layer, a table of figures' caption, a view that adds an
artist, a time parameter. Not strict (checking a project), those are left
out of the model: a project may hold them, and `semantic.py` checks them
itself. A view's added artists are then checked as artists of their panel.

Nothing is guessed: a value the format refuses is refused by pfig, naming
its place (`figure.panels[0].artists[2].color`).
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

import pfig

from . import refs

# The writer's calendar names (AxisDataType.time_series) as the format's.
CALENDARS = {None: None, "": None, "CalendarDay": "day", "monthOrdinal1970": "month"}
CALENDAR_NAMES = {"day": "CalendarDay", "month": "monthOrdinal1970"}


class AdapterError(ValueError):
    """A figure says something the `.pfig` format cannot hold."""


def evaluate(expression: str) -> Any:
    """A Dhall expression the writer rendered (it names `Limelight.`), as JSON."""
    from . import dhall_subset
    from .writer import LANGUAGE_REFERENCE_DIR

    return dhall_subset.loads(f"let Limelight = ./limelight-v1.dhall in {expression}", base=LANGUAGE_REFERENCE_DIR)


def _column(ref: str) -> tuple[str, str]:
    return refs.parse_column_ref(ref)


def _range(limit: Mapping[str, Any], axis: str) -> pfig.NumberRange | pfig.TimeRange:
    if f"{axis}Lower" in limit:
        return pfig.NumberRange(lower=limit[f"{axis}Lower"], upper=limit[f"{axis}Upper"])
    return pfig.TimeRange(start=limit[f"{axis}Start"], end=limit[f"{axis}End"])


def _limit_axis(limit: Mapping[str, Any]) -> str:
    return "x" if any(key.startswith("x") for key in limit) else "y"


def _ordered(range_: pfig.NumberRange | pfig.TimeRange) -> pfig.NumberRange | pfig.TimeRange:
    """Limits as the viewer always drew them, low to high (an axis drawn
    high to low says `inverted`)."""
    if isinstance(range_, pfig.NumberRange) and range_.lower > range_.upper:
        return pfig.NumberRange(lower=range_.upper, upper=range_.lower)
    return range_


def axis(spec: Mapping[str, Any], *, limits: Any = None) -> pfig.ContinuousAxis | pfig.TimeAxis | pfig.DiscreteAxis:
    """An AxisSpec as the format's axis."""
    data_type = spec["dataType"]
    common = {"label": spec.get("label"), "share_group": spec.get("shareGroup"),
              "inverted": True if spec.get("inverted") else None}
    if data_type == "discrete" or (isinstance(data_type, dict) and set(data_type) == {"categories"}):
        categories = data_type.get("categories") if isinstance(data_type, dict) else None
        if limits is not None:
            raise AdapterError(f"axis {spec['id']!r} is discrete, and a discrete axis takes no limits")
        return pfig.DiscreteAxis(**common, categories=tuple(categories) if categories else None)
    if "calendar" in data_type:
        calendar = data_type.get("calendar")
        if calendar not in CALENDARS:
            raise AdapterError(f"axis {spec['id']!r} has calendar {calendar!r}, which the format has not")
        return pfig.TimeAxis(**common, limits=limits, calendar=CALENDARS[calendar])
    scale = data_type.get("scale")
    return pfig.ContinuousAxis(**common, limits=limits, unit=data_type.get("unit") or None,
                               scale="log" if scale == "Log" else None)


def _visible_when(artist: Mapping[str, Any]) -> pfig.VisibleWhen | None:
    match = artist.get("visibleWhen")
    if match is None:
        return None
    return pfig.VisibleWhen(parameter=match["controlParameter"], equals=match["value"])


def artist(spec: Mapping[str, Any]) -> pfig.Line | pfig.Scatter | pfig.Stem | pfig.TimeSeries | pfig.Image:
    """A PlotArtist as the format's artist."""
    kind = refs.artist_kind(spec)
    common = {"label": spec.get("label"), "visible_when": _visible_when(spec)}
    if kind == "image":
        data, image = _column(spec["image"])
        return pfig.Image(data=data, image=image, **common, colormap=spec.get("colormap"), vmin=spec.get("vmin"),
                          vmax=spec.get("vmax"), scale=spec.get("scale"), colorbar=spec.get("colorbar"),
                          color_label=spec.get("colorLabel"), interpolation=spec.get("interpolation"),
                          aspect=spec.get("aspect"), alpha=spec.get("alpha"), missing_color=spec.get("missingColor"))
    data, y = _column(spec["y"])

    def same(field: str) -> str | None:
        ref = spec.get(field)
        if ref is None:
            return None
        other, column = _column(ref)
        if other != data:
            raise AdapterError(f"artist {spec['id']!r} pairs columns of datasets {data!r} and {other!r}; the columns "
                               "one artist draws together are in one table of one dataset")
        return column

    if kind == "timeSeries":
        if spec.get("transform", "identity") != "identity":
            raise AdapterError(f"artist {spec['id']!r} has transform {spec['transform']!r}; only identity is drawn")
        return pfig.TimeSeries(data=data, y=y, **common, color=spec.get("color"), fill_color=spec.get("fillColor"),
                               fill_alpha=spec.get("fillAlpha"), target_buckets=spec.get("targetBuckets"),
                               missing_marker=spec.get("missingMarker"))
    if kind == "stem":
        baseline = spec.get("baseline")
        return pfig.Stem(data=data, y=y, x=same("x"), **common, baseline=baseline if baseline else None,
                         color=spec.get("color"))
    if kind == "scatter":
        color_by = same("colorBy")
        colorbar = spec.get("colorbar")
        # No colorBy has no colour bar: a `false` beside none says nothing.
        if color_by is None and colorbar is False:
            colorbar = None
        return pfig.Scatter(data=data, y=y, x=same("x"), **common, color=spec.get("color"), color_by=color_by,
                            colorbar=colorbar, color_label=spec.get("colorLabel"), size_by=same("sizeBy"),
                            size=spec.get("size"), marker=spec.get("marker"), alpha=spec.get("alpha"),
                            edge_color=spec.get("edgeColor"), edge_width=spec.get("edgeWidth"))
    fill = None
    if spec.get("fillColor") is not None:
        fill = pfig.Fill(color=spec["fillColor"], alpha=spec.get("fillAlpha"), baseline=spec.get("fillBaseline"))
    elif spec.get("fillAlpha") is not None or spec.get("fillBaseline") is not None:
        raise AdapterError(f"artist {spec['id']!r} has a fill alpha or baseline and no fill colour")
    return pfig.Line(data=data, y=y, x=same("xOverride"), **common, color=spec.get("color"), alpha=spec.get("alpha"),
                     line_style=spec.get("linestyle"), line_width=spec.get("linewidth"),
                     draw_style=spec.get("drawStyle"), marker=spec.get("marker"),
                     missing_marker=spec.get("missingMarker"), fill=fill)


def _limit_of(action: Mapping[str, Any]) -> Mapping[str, Any] | None:
    limit = action.get("AxesActionSetLimits")
    if limit is not None:
        return limit
    keys = set(action)
    if keys in ({"xLower", "xUpper"}, {"xStart", "xEnd"}, {"yLower", "yUpper"}, {"yStart", "yEnd"}):
        return action
    return None


def decoration(spec: Mapping[str, Any]) -> pfig.XSpan | pfig.YSpan | pfig.Rect | pfig.Arrow:
    """An AxesDecorator as the format's decoration."""
    spec = spec.get("AxesActionAddDecorator", spec)
    if "arrow" in spec:
        arrow = spec["arrow"]
        dx, dy = spec.get("labelOffsetDx"), spec.get("labelOffsetDy")
        offset = None
        if dx is not None or dy is not None:
            offset = (dx if dx is not None else 8.0, dy if dy is not None else 8.0)
        return pfig.Arrow(start=(arrow["start"]["x"], arrow["start"]["y"]), end=(arrow["end"]["x"], arrow["end"]["y"]),
                          label=spec.get("label"), color=spec.get("color"), label_at=spec.get("labelAt"),
                          label_offset=offset)
    if "xLimit" in spec and "yLimit" in spec:
        return pfig.Rect(x_range=_range(spec["xLimit"], "x"), y_range=_range(spec["yLimit"], "y"),
                         label=spec.get("floatingLabel"), color=spec.get("color"), alpha=spec.get("alpha"))
    if "xLimit" in spec or "yLimit" in spec:
        name = "x" if "xLimit" in spec else "y"
        limit = spec[f"{name}Limit"]
        if _limit_axis(limit) != name:
            raise AdapterError(f"a {'vertical' if name == 'x' else 'horizontal'} span's limit is on the {_limit_axis(limit)} axis")
        kind = pfig.XSpan if name == "x" else pfig.YSpan
        return kind(range=_range(limit, name), label=spec.get("floatingLabel"), color=spec.get("color"),
                    alpha=spec.get("alpha"), line_width=spec.get("linewidth"))
    raise AdapterError(f"an axes action the format has not: {dict(spec)!r}")


def _is_artist(action: Mapping[str, Any]) -> bool:
    return "y" in action or "image" in action


class _Figure:
    def __init__(self, figure: Mapping[str, Any], *, strict: bool) -> None:
        self.figure, self.strict = figure, strict
        self.panel_ids = {spec["id"]: index for index, spec in enumerate(figure["axesSpecs"])}
        # Artists a view adds, by panel: checked as the panel's own (not strict only).
        self.view_artists: dict[str, list[Any]] = {}

    def refuse(self, text: str) -> None:
        raise AdapterError(f"figure {self.figure['id']!r}: {text}")

    def panel(self, spec: Mapping[str, Any]) -> pfig.Panel:
        artists, decorations = [], []
        limits: dict[str, Any] = {}
        for action in spec["actions"]:
            if _is_artist(action):
                artists.append(artist(action))
                continue
            limit = _limit_of(action)
            if limit is not None:
                name = _limit_axis(limit)
                # The last limits of an axis are the ones drawn.
                limits[name] = _ordered(_range(limit, name))
                continue
            decorations.append(decoration(action))
        artists.extend(self.view_artists.get(spec["id"], ()))
        frame = spec.get("frame")
        return pfig.Panel(
            id=spec["id"],
            x=axis(spec["xAxis"], limits=limits.get("x")),
            y=axis(spec["yAxis"], limits=limits.get("y")),
            artists=artists, decorations=decorations, title=spec.get("title"), caption=spec.get("caption"),
            legend=spec.get("legend"), height=spec.get("heightRatio"),
            frame=None if frame is None else pfig.Frame(left=frame["left"], bottom=frame["bottom"],
                                                        width=frame["width"], height=frame["height"]))

    def view(self, spec: Mapping[str, Any]) -> pfig.View:
        if spec["ref"] != self.figure["id"]:
            self.refuse(f"view {spec['id']!r} is of figure {spec['ref']!r}")
        actions = []
        for binding in spec["actions"]:
            panel = binding["ref"]
            if panel not in self.panel_ids:
                self.refuse(f"view {spec['id']!r} names panel {panel!r}, which the figure has not")
            action = binding["action"]
            if _is_artist(action):
                if self.strict:
                    self.refuse(f"view {spec['id']!r} adds an artist to panel {panel!r}, which a figure package "
                                "cannot carry: a view only sets limits and adds decorations")
                self.view_artists.setdefault(panel, []).append(artist(action))
                continue
            limit = _limit_of(action)
            if limit is not None:
                name = _limit_axis(limit)
                actions.append(pfig.SetLimits(panel=panel, axis=name, range=_ordered(_range(limit, name))))
            else:
                actions.append(pfig.AddDecoration(panel=panel, decoration=decoration(action)))
        return pfig.View(id=spec["id"], actions=actions)

    def table(self, spec: Mapping[str, Any]) -> pfig.Table:
        def width(value: Any) -> Any:
            if value is None:
                return None
            if value == "auto":
                return pfig.Auto()
            if "widthMm" in value:
                return pfig.Millimetres(value=value["widthMm"])
            return pfig.Share(value=value["widthShare"])

        return pfig.Table(
            data=spec["data"], title=spec.get("title"), caption=spec.get("caption"), columns=spec.get("columns"),
            row_limit=spec.get("rowLimit"),
            column_formats=[pfig.ColumnFormat(column=item["column"],
                                              alignment=None if item.get("alignment") is None else item["alignment"].lower(),
                                              format=item.get("format"), width=width(item.get("width")))
                            for item in spec["columnFormats"]],
            header_style=[style.lower() for style in spec["headerStyle"]],
            cell_styles=[pfig.CellStyle(styles=[style.lower() for style in rule["styles"]],
                                        row=rule["selector"].get("row"), column=rule["selector"].get("column"))
                         for rule in spec["cellStyles"]])

    def map(self, spec: Mapping[str, Any]) -> pfig.Map | None:
        points, limits = [], None
        for action in spec["actions"]:
            action = action.get("MapActionSetLimits") or action.get("MapActionAddDatasetScatter") or action
            if "longitudeLower" in action:
                limits = pfig.MapLimits(longitude_lower=action["longitudeLower"],
                                        longitude_upper=action["longitudeUpper"],
                                        latitude_lower=action["latitudeLower"], latitude_upper=action["latitudeUpper"])
            elif "longitude" in action:
                data, longitude = _column(action["longitude"])
                columns = {}
                for field in ("latitude", "colorBy", "sizeBy"):
                    if action.get(field) is not None:
                        other, columns[field] = _column(action[field])
                        if other != data:
                            self.refuse(f"map {spec['id']!r} pairs columns of datasets {data!r} and {other!r}")
                points.append(pfig.MapPoints(data=data, longitude=longitude, latitude=columns["latitude"],
                                             label=action.get("label"), color_by=columns.get("colorBy"),
                                             size_by=columns.get("sizeBy")))
            elif "path" in action:
                if self.strict:
                    self.refuse(f"map {spec['id']!r} draws a GeoJSON layer, which a figure package cannot carry "
                                "yet; add the figure in the report")
            else:
                self.refuse(f"map {spec['id']!r} has an action the format has not: {dict(action)!r}")
        if not points:
            if self.strict:
                self.refuse(f"map {spec['id']!r} draws no points")
            return None
        return pfig.Map(points=points, title=spec.get("title"), caption=spec.get("caption"), limits=limits)


def parameter(spec: Mapping[str, Any]) -> pfig.DiscreteParameter | pfig.IntegerParameter | pfig.FloatParameter:
    """A ControlParameter as the format's parameter: every field said (a
    discrete one's default, when it gives none, is its first option, as the
    viewer starts it)."""
    data_type = spec["dataType"]
    if "options" in data_type:
        options = [pfig.Option(value=item["value"], label=item["label"]) for item in data_type["options"]]
        default = data_type.get("default")
        return pfig.DiscreteParameter(id=spec["id"], label=spec["label"], options=options,
                                      default=default if default is not None else (options[0].value if options else ""))
    for kind, model in (("integer", pfig.IntegerParameter), ("float", pfig.FloatParameter)):
        if f"{kind}Default" in data_type or f"{kind}Min" in data_type or f"{kind}Max" in data_type or not data_type:
            values = [data_type.get(f"{kind}{name}") for name in ("Default", "Min", "Max")]
            if None in values:
                raise AdapterError(f"control parameter {spec['id']!r} needs a default, a min and a max to be in a "
                                   "figure: a slider steps between them")
            default, minimum, maximum = values
            if kind == "float":
                default, minimum, maximum = float(default), float(minimum), float(maximum)
            return model(id=spec["id"], label=spec["label"], min=minimum, max=maximum, default=default)
    raise AdapterError(f"control parameter {spec['id']!r} is a time parameter, which no control sets and the format "
                       "has not")


def _used_parameters(figure: pfig.Figure) -> list[str]:
    used: list[str] = []
    for panel in figure.panels:
        for item in panel.artists:
            if item.visible_when is not None:
                used.append(item.visible_when.parameter)
    for form in figure.forms:
        used.extend(control.parameter for control in form.controls)
    return list(dict.fromkeys(used))


def used_datasets(figure: pfig.Figure) -> list[str]:
    """The ids of the datasets a figure draws, in the order it first names them."""
    used = [item.data for panel in figure.panels for item in panel.artists]
    used += [table.data for table in figure.tables]
    used += [points.data for map_ in figure.maps for points in map_.points]
    return list(dict.fromkeys(used))


def to_pfig(
    figure: Mapping[str, Any],
    views: Iterable[Mapping[str, Any]],
    parameters: Mapping[str, Mapping[str, Any]],
    datasets: Mapping[str, Any],
    *,
    held: Iterable[str] = (),
    strict: bool = True,
) -> pfig.FigurePackage:
    """The figure package of one manifest figure (`figure`, as JSON), with
    its `views` (at least one, else one named after the figure) and the
    control `parameters` it may use (by id; only those it uses are taken).
    `datasets` are the recordings by id (`ss.RecordingSpec`, for their
    `dataSha256`): those it draws are listed, `held` ones as held and the
    rest as referenced. AdapterError for what the format cannot hold;
    pfig.Error, from pfig, for a value it refuses."""
    converter = _Figure(figure, strict=strict)
    if strict and figure.get("listCaption") is not None:
        converter.refuse("its list caption (the table of figures' text) is not in the .pfig format; give it a caption")
    package_views = [converter.view(view) for view in views] or [pfig.View(id=figure["id"])]
    size = figure.get("size")
    if size is not None:
        width = size.get("width")
        if width is not None:
            width = (pfig.Millimetres if width["unit"] == "millimetres" else pfig.Percent)(value=width["value"])
        size = pfig.Size(width=width, aspect=size.get("aspect"))
    maps = [found for spec in figure["mapSpecs"] if (found := converter.map(spec)) is not None]
    forms = []
    for spec in figure["formSpecs"]:
        controls = []
        for control in spec["controls"]:
            parameter_spec = parameters.get(control["controlParameter"])
            if parameter_spec is None:
                converter.refuse(f"form {spec['id']!r} sets control parameter {control['controlParameter']!r}, "
                                 "which there is not")
            # A dropdown and a slider are one record once rendered: the parameter says which.
            kind = pfig.Dropdown if "options" in parameter_spec["dataType"] else pfig.Slider
            controls.append(kind(parameter=control["controlParameter"], label=control.get("label")))
        forms.append(pfig.Form(controls=controls, title=spec.get("title"), caption=spec.get("caption")))
    model = pfig.Figure(
        id=figure["id"], title=figure["title"], caption=figure.get("caption"), size=size,
        panels=[converter.panel(spec) for spec in figure["axesSpecs"]],
        tables=[converter.table(spec) for spec in figure["tableViewSpecs"]],
        maps=maps, forms=forms)
    used = []
    for parameter_id in _used_parameters(model):
        if parameter_id not in parameters:
            converter.refuse(f"it names control parameter {parameter_id!r}, which there is not")
        used.append(parameter(parameters[parameter_id]))
    held = set(held)
    listed = []
    for dataset_id in used_datasets(model):
        spec = datasets.get(dataset_id)
        if spec is None:
            converter.refuse(f"it draws dataset {dataset_id!r}, which there is not")
        kind = pfig.HeldDataset if dataset_id in held else pfig.ReferencedDataset
        listed.append(kind.of(spec))
    return pfig.FigurePackage(datasets=listed, parameters=used, figure=model, views=package_views)


__all__ = ["AdapterError", "CALENDARS", "CALENDAR_NAMES", "evaluate", "to_pfig", "used_datasets"]
