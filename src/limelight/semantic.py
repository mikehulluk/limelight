from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Iterable

import lightspeed
import seriessource as ss
from matplotlib.colors import is_color_like

from . import refs
from .datasets import COORDINATE_DTYPES, MAX_ARTIST_ROWS, table_rows
from .metadata import METADATA_TYPES, MetadataError, parse_metadata_value
from .reader import LimelightError
from .typography import validate_fonts_and_typography

# matplotlib's one-character marker codes, which the app draws with as they are.
_VALID_MARKERS = (
    ".", ",", "o", "v", "^", "<", ">", "1", "2", "3", "4", "8",
    "s", "p", "P", "*", "h", "H", "+", "x", "X", "D", "d", "|", "_",
)
# "none" draws a line artist's markers alone, as a raster of events.
_VALID_LINESTYLES = ("-", "--", "-.", ":", "none")


@dataclass(frozen=True)
class AxisLimitShape:
    axis: str
    kind: str


def verify_datasets(datasets: dict[str, Any]) -> list[str]:
    """`verify`'s reading of every dataset: `spec.verify()`, which reads each
    block and checks it, and every value as reading does (types, categories,
    status codes, the order of times). A dataset reading a `url` file not
    downloaded is not read: returned, a line each, for UNCHECKED."""
    unchecked = []
    for dataset_id, spec in datasets.items():
        missing = [url for url in spec.urls() if not url.downloaded()]
        if missing:
            unchecked.extend(f"{dataset_id}: {url.url} is not downloaded" for url in missing)
            continue
        try:
            spec.verify()
        except ss.Error as error:
            raise LimelightError(f"dataset {dataset_id!r}: {error}") from error
    return unchecked


def validate_manifest_semantics(manifest: dict[str, Any], datasets: dict[str, Any]) -> None:
    """Checks the manifest against itself and its `datasets` (seriessource
    `RecordingSpec`s by id, as `LimelightPackage.datasets()` loads them)."""
    validator = _SemanticValidator(manifest, datasets)
    validator.validate()


def axis_limit_shape(limit: dict[str, Any]) -> AxisLimitShape:
    if "xStart" in limit and "xEnd" in limit:
        return AxisLimitShape(axis="x", kind="timeSeries")
    if "xLower" in limit and "xUpper" in limit:
        return AxisLimitShape(axis="x", kind="continuous")
    if "yStart" in limit and "yEnd" in limit:
        return AxisLimitShape(axis="y", kind="timeSeries")
    if "yLower" in limit and "yUpper" in limit:
        return AxisLimitShape(axis="y", kind="continuous")
    raise TypeError(f"Unknown AxisLimit payload: {limit!r}")


def is_axis_limit_payload(value: dict[str, Any]) -> bool:
    return (
        ("xStart" in value and "xEnd" in value)
        or ("xLower" in value and "xUpper" in value)
        or ("yStart" in value and "yEnd" in value)
        or ("yLower" in value and "yUpper" in value)
    )


def axis_data_type_signature(axis_spec: dict[str, Any]) -> str:
    return json.dumps(axis_spec["dataType"], sort_keys=True, separators=(",", ":"))


AXIS_SCALES = {"Linear", "Log"}


def axis_data_type_kind(axis_spec: dict[str, Any]) -> str:
    data_type = axis_spec["dataType"]
    # A bare "discrete" is how packages written before categories spell it.
    if data_type == "discrete":
        return "discrete"
    keys = set(data_type.keys())
    if keys == {"categories"}:
        return "discrete"
    if keys == {"calendar"}:
        return "timeSeries"
    if keys == {"unit", "scale"}:
        return "continuous"
    raise LimelightError(f"AxisSpec {axis_spec.get('id', '?')!r} has unrecognized dataType shape {data_type!r}")


def axis_categories(axis_spec: dict[str, Any]) -> list[str] | None:
    """The categories a discrete axis fixes, in order, or None to take them in
    order of first appearance (an empty list, or a package from before
    categories)."""
    data_type = axis_spec["dataType"]
    if isinstance(data_type, dict):
        return data_type["categories"] or None
    return None


def control_parameter_data_type_kind(control_parameter: dict[str, Any]) -> str:
    data_type = control_parameter["dataType"]
    if "discrete" in data_type or "options" in data_type:
        return "discrete"
    if "integer" in data_type or "integerDefault" in data_type:
        return "integer"
    if "float" in data_type or "floatDefault" in data_type:
        return "float"
    if "time" in data_type or "timeDefault" in data_type:
        return "time"
    raise TypeError(f"ControlParameter {control_parameter['id']!r} has unknown dataType payload {data_type!r}")


def control_parameter_data_type_payload(control_parameter: dict[str, Any]) -> dict[str, Any]:
    data_type = control_parameter["dataType"]
    kind = control_parameter_data_type_kind(control_parameter)
    if kind in data_type:
        return data_type[kind]
    return data_type


def control_parameter_default_min_max(data_type: dict[str, Any], kind: str) -> tuple[Any, Any, Any]:
    if kind == "integer":
        return data_type.get("integerDefault"), data_type.get("integerMin"), data_type.get("integerMax")
    if kind == "float":
        return data_type.get("floatDefault"), data_type.get("floatMin"), data_type.get("floatMax")
    if kind == "time":
        return data_type.get("timeDefault"), data_type.get("timeMin"), data_type.get("timeMax")
    raise TypeError(f"ControlParameter kind {kind!r} does not have min/max fields")


def optional_field(record: dict[str, Any], field: str) -> Any | None:
    return record[field] if field in record else None


def iter_axes_actions(axes_spec: dict[str, Any], figure_view_actions: Iterable[dict[str, Any]] = ()) -> Iterable[dict[str, Any]]:
    yield from axes_spec["actions"]
    for action_binding in figure_view_actions:
        yield action_binding["action"]


def _is_timeseries_artist(artist: dict[str, Any]) -> bool:
    return "transform" in artist


class _SemanticValidator:
    def __init__(self, manifest: dict[str, Any], datasets: dict[str, Any]) -> None:
        self.manifest = manifest
        self.control_parameters = {control_parameter["id"]: control_parameter for control_parameter in manifest["controlParameters"]}
        self.datasets = datasets
        self.figures = {figure["id"]: figure for figure in manifest["figures"]}
        self.figure_views = {figure_view["id"]: figure_view for figure_view in manifest["figureViews"]}
        self.axes_specs: dict[str, dict[str, Any]] = {}
        self.dataset_arrays: dict[str, set[str]] = {}

    def validate(self) -> None:
        self._validate_metadata()
        self._require_unique_ids("ControlParameter", self.manifest["controlParameters"])
        self._require_unique_ids("FigureSpec", self.manifest["figures"])
        self._require_unique_ids("FigureView", self.manifest["figureViews"])
        self._require_unique_ids("ImageAsset", self.manifest.get("assets") or [])
        self._require_unique_ids("CodeTokens", self.manifest.get("codeTokens") or [])
        self._collect_dataset_arrays()
        self._validate_control_parameters()
        self._collect_axes_specs()
        self._validate_axis_share_groups()
        self._validate_figures()
        self._validate_figure_views()
        self._validate_assets()
        self._validate_story()
        validate_fonts_and_typography(self.manifest)

    def _validate_metadata(self) -> None:
        seen: set[str] = set()
        for entry in self.manifest.get("metadata") or []:
            name = entry["name"]
            if not name.strip():
                raise LimelightError("Metadata entry has an empty name")
            if name in seen:
                raise LimelightError(f"Metadata {name!r} is declared more than once")
            seen.add(name)
            if entry["type"] not in METADATA_TYPES:
                raise LimelightError(
                    f"Metadata {name!r} has unknown type {entry['type']!r}; expected one of {', '.join(METADATA_TYPES)}"
                )
            try:
                parse_metadata_value(entry["type"], entry["value"])
            except MetadataError as error:
                raise LimelightError(f"Metadata {name!r}: {error}") from None

    def _require_unique_ids(self, label: str, items: list[dict[str, Any]]) -> None:
        seen: set[str] = set()
        for item in items:
            item_id = item["id"]
            if item_id in seen:
                raise LimelightError(f"{label} id {item_id!r} is declared more than once")
            seen.add(item_id)

    def _collect_axes_specs(self) -> None:
        seen_axis_ids: set[str] = set()
        for figure in self.manifest["figures"]:
            for axes_spec in figure["axesSpecs"]:
                axes_id = axes_spec["id"]
                if axes_id in self.axes_specs:
                    raise LimelightError(f"AxesSpec id {axes_id!r} is declared more than once")
                self.axes_specs[axes_id] = axes_spec
                for axis_name in ("xAxis", "yAxis"):
                    axis_spec = axes_spec[axis_name]
                    axis_id = axis_spec["id"]
                    if axis_id in seen_axis_ids:
                        raise LimelightError(f"AxisSpec id {axis_id!r} is declared more than once")
                    seen_axis_ids.add(axis_id)
                    self._validate_axis_data_type(axis_spec)

    def _validate_axis_data_type(self, axis_spec: dict[str, Any]) -> None:
        kind = axis_data_type_kind(axis_spec)
        if kind == "continuous":
            scale = axis_spec["dataType"]["scale"]
            if scale not in AXIS_SCALES:
                raise LimelightError(f"AxisSpec {axis_spec['id']!r} has unknown scale {scale!r}")
        if kind == "discrete":
            categories = axis_categories(axis_spec)
            if categories is not None and len(set(categories)) != len(categories):
                raise LimelightError(f"AxisSpec {axis_spec['id']!r} repeats a category")

    def _collect_dataset_arrays(self) -> None:
        for dataset_id, spec in self.datasets.items():
            self.dataset_arrays[dataset_id] = {column.name for table in spec.tables for column in table.columns}

    def _validate_control_parameters(self) -> None:
        for control_parameter in self.manifest["controlParameters"]:
            kind = control_parameter_data_type_kind(control_parameter)
            data_type = control_parameter_data_type_payload(control_parameter)
            if kind == "discrete":
                self._validate_discrete_control_parameter(control_parameter, data_type)
                continue
            if kind == "integer":
                self._validate_bounded_control_parameter(control_parameter, data_type, kind)
                continue
            if kind == "float":
                self._validate_bounded_control_parameter(control_parameter, data_type, kind)
                continue
            if kind == "time":
                self._validate_bounded_control_parameter(control_parameter, data_type, kind)
                continue
            raise TypeError(f"ControlParameter {control_parameter['id']!r} has unknown dataType kind {kind!r}")

    def _validate_discrete_control_parameter(self, control_parameter: dict[str, Any], data_type: dict[str, Any]) -> None:
        options = data_type["options"]
        if not options:
            raise LimelightError(f"Discrete control parameter {control_parameter['id']!r} must declare at least one option")
        values: set[str] = set()
        for option in options:
            value = option["value"]
            if value in values:
                raise LimelightError(f"Discrete control parameter {control_parameter['id']!r} repeats option value {value!r}")
            values.add(value)
        default = data_type.get("default")
        if default is not None and default not in values:
            raise LimelightError(f"Discrete control parameter {control_parameter['id']!r} default {default!r} is not an option")

    def _validate_bounded_control_parameter(self, control_parameter: dict[str, Any], data_type: dict[str, Any], kind: str) -> None:
        default, minimum, maximum = control_parameter_default_min_max(data_type, kind)
        if minimum is not None and maximum is not None and minimum > maximum:
            raise LimelightError(f"ControlParameter {control_parameter['id']!r} min {minimum!r} is greater than max {maximum!r}")
        if default is not None and minimum is not None and default < minimum:
            raise LimelightError(f"ControlParameter {control_parameter['id']!r} default {default!r} is below min {minimum!r}")
        if default is not None and maximum is not None and default > maximum:
            raise LimelightError(f"ControlParameter {control_parameter['id']!r} default {default!r} is above max {maximum!r}")

    def _validate_axis_share_groups(self) -> None:
        groups: dict[str, tuple[str, str]] = {}
        for axes_spec in self.axes_specs.values():
            for axis_name in ("xAxis", "yAxis"):
                axis_spec = axes_spec[axis_name]
                share_group = optional_field(axis_spec, "shareGroup")
                if share_group is None:
                    continue
                signature = axis_data_type_signature(axis_spec)
                existing = groups.get(share_group)
                if existing is None:
                    groups[share_group] = (axis_spec["id"], signature)
                    continue
                existing_axis_id, existing_signature = existing
                if existing_signature != signature:
                    raise LimelightError(
                        f"Axis shareGroup {share_group!r} mixes incompatible AxisDataType values: "
                        f"{existing_axis_id!r} has {existing_signature}, {axis_spec['id']!r} has {signature}"
                    )

    def _validate_figures(self) -> None:
        for figure in self.manifest["figures"]:
            self._validate_figure_size(figure)
            for axes_spec in figure["axesSpecs"]:
                self._validate_panel_geometry(figure, axes_spec)
                self._validate_axes_spec(figure, axes_spec)
            for map_spec in figure["mapSpecs"]:
                self._validate_map_spec(figure, map_spec)
            for form_spec in figure["formSpecs"]:
                for control in form_spec["controls"]:
                    self._validate_control(form_spec, control)
            for table_view_spec in figure["tableViewSpecs"]:
                self._validate_table_view_spec(figure, table_view_spec)

    def _validate_figure_size(self, figure: dict[str, Any]) -> None:
        size = optional_field(figure, "size")
        if size is None:
            return
        figure_id = figure["id"]
        width = optional_field(size, "width")
        if width is not None:
            value = float(width["value"])
            if value <= 0:
                raise LimelightError(f"FigureSpec {figure_id!r} size width {value!r} must be positive")
            if width["unit"] == "percent" and value > 100:
                raise LimelightError(f"FigureSpec {figure_id!r} size width {value!r}% is wider than the column")
        aspect = optional_field(size, "aspect")
        if aspect is not None and float(aspect) <= 0:
            raise LimelightError(f"FigureSpec {figure_id!r} size aspect {aspect!r} must be positive")

    def _validate_panel_geometry(self, figure: dict[str, Any], axes_spec: dict[str, Any]) -> None:
        where = f"FigureSpec {figure['id']!r} AxesSpec {axes_spec['id']!r}"
        height_ratio = optional_field(axes_spec, "heightRatio")
        if height_ratio is not None and float(height_ratio) <= 0:
            raise LimelightError(f"{where} heightRatio {height_ratio!r} must be positive")
        frame = optional_field(axes_spec, "frame")
        if frame is None:
            return
        left, bottom = float(frame["left"]), float(frame["bottom"])
        width, height = float(frame["width"]), float(frame["height"])
        if width <= 0 or height <= 0:
            raise LimelightError(f"{where} frame must have a positive width and height")
        if left < 0 or bottom < 0 or left + width > 1 + 1e-9 or bottom + height > 1 + 1e-9:
            raise LimelightError(f"{where} frame must lie within the figure (0..1 on each axis)")

    def _validate_figure_views(self) -> None:
        for figure_view in self.manifest["figureViews"]:
            self._validate_figure_view(figure_view)

    def _validate_axes_spec(self, figure: dict[str, Any], axes_spec: dict[str, Any]) -> None:
        for action in axes_spec["actions"]:
            self._validate_axes_action(figure["id"], axes_spec, action)

    def _validate_axes_action(self, figure_id: str, axes_spec: dict[str, Any], action: dict[str, Any]) -> None:
        if "y" in action:
            self._validate_plot_artist(figure_id, axes_spec, action)
            return
        limit = action.get("AxesActionSetLimits")
        if limit is not None:
            self._validate_axis_limit(axes_spec, limit)
            return
        if is_axis_limit_payload(action):
            self._validate_axis_limit(axes_spec, action)
            return
        decorator = action.get("AxesActionAddDecorator")
        if decorator is not None:
            self._validate_axes_decorator(axes_spec, decorator)
            return
        if "xLimit" in action or "yLimit" in action or "arrow" in action:
            self._validate_axes_decorator(axes_spec, action)
            return
        raise LimelightError(f"AxesSpec {axes_spec['id']!r} has unknown AxesAction payload {action!r}")

    def _artist_error(self, figure_id: str, axes_spec: dict[str, Any], artist: dict[str, Any], text: str) -> LimelightError:
        return LimelightError(f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} {text}")

    def _validate_plot_artist(self, figure_id: str, axes_spec: dict[str, Any], artist: dict[str, Any]) -> None:
        kind = refs.artist_kind(artist)
        x_kind = axis_data_type_kind(axes_spec["xAxis"])
        if x_kind == "discrete" and kind not in ("line", "scatter", "stem"):
            raise self._artist_error(figure_id, axes_spec, artist, "cannot use a discrete x-axis; only line/scatter/stem artists support it")
        if axis_data_type_kind(axes_spec["yAxis"]) == "discrete" and kind not in ("line", "scatter"):
            raise self._artist_error(figure_id, axes_spec, artist, "cannot use a discrete y-axis; only line/scatter artists support it")
        # The columns the artist pairs: all in one table of one dataset.
        fields = ["y", "x"] if kind in ("scatter", "stem") else ["y", "xOverride"]
        if kind == "scatter":
            fields += ["colorBy", "sizeBy"]
        refs_used = [(field, artist[field]) for field in fields if artist.get(field) is not None]
        dataset_id = None
        for field, ref in refs_used:
            ref_dataset_id, array_name = refs.parse_column_ref(ref)
            if ref_dataset_id not in self.dataset_arrays:
                raise self._artist_error(figure_id, axes_spec, artist, f"{field} references unknown dataset {ref_dataset_id!r}")
            if array_name not in self.dataset_arrays[ref_dataset_id]:
                raise self._artist_error(
                    figure_id, axes_spec, artist, f"{field} references missing array {array_name!r} in dataset {ref_dataset_id!r}"
                )
            if dataset_id is not None and ref_dataset_id != dataset_id:
                raise self._artist_error(
                    figure_id, axes_spec, artist,
                    f"pairs columns of datasets {dataset_id!r} and {ref_dataset_id!r}; the columns one artist draws "
                    "together are in one table of one dataset",
                )
            dataset_id = ref_dataset_id
        spec = self.datasets[dataset_id]
        columns = [refs.parse_column_ref(ref)[1] for _, ref in refs_used]
        tables = {spec.table_of(column).name for column in columns}
        if len(tables) > 1:
            raise self._artist_error(
                figure_id, axes_spec, artist,
                f"pairs columns of tables {', '.join(sorted(map(repr, tables)))} of dataset {dataset_id!r}; the "
                "columns one artist draws together are in one table",
            )
        table = spec.table_of(columns[0])
        x_axis_kind = lightspeed.axis_kind(table)
        self._require_placeable(figure_id, axes_spec, artist, table, kind)
        if kind in ("line", "scatter", "stem"):
            rows = table_rows(table)
            if rows > MAX_ARTIST_ROWS:
                raise self._artist_error(
                    figure_id, axes_spec, artist,
                    f"draws dataset {dataset_id!r}, whose table {table.name!r} has {rows:,} rows: a {kind} artist "
                    f"reads at most {MAX_ARTIST_ROWS:,}; draw it with a timeSeries artist",
                )
        from_x = kind == "timeSeries" or (kind == "line" and artist.get("xOverride") is None)
        if from_x and x_kind == "timeSeries":
            # A line's x is its table's x; on a time axis that x has to put
            # rows on a clock or a calendar. Elapsed time drawn there would
            # read as dates near 1970, and row numbers as nothing at all.
            if table.x is None:
                raise self._artist_error(
                    figure_id, axes_spec, artist,
                    f"draws against a time axis, but dataset {dataset_id!r} has no x column to take its x values "
                    "from",
                )
            if x_axis_kind.startswith("elapsed"):
                raise self._artist_error(
                    figure_id, axes_spec, artist,
                    f"draws against a timeSeries axis, but dataset {dataset_id!r}'s x column {table.x!r} is "
                    f"elapsed time ({x_axis_kind}); make it datetimes (a range from a moment), or use a continuous "
                    "axis with the time unit as its label",
                )
        if kind == "timeSeries" and artist["transform"] != "identity":
            raise self._artist_error(figure_id, axes_spec, artist, "has an unsupported transform; only identity is supported")
        visible_when = artist.get("visibleWhen")
        if visible_when is not None:
            self._require_text_control_parameter(visible_when["controlParameter"], f"artist {artist['id']!r} visibleWhen")
        for color_field in ("color", "fillColor", "edgeColor"):
            color = artist.get(color_field)
            if color is not None and not is_color_like(color):
                raise LimelightError(
                    f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                    f"has an invalid {color_field} {color!r}"
                )
        fill_alpha = artist.get("fillAlpha")
        if fill_alpha is not None and not 0.0 <= float(fill_alpha) <= 1.0:
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"fillAlpha {fill_alpha!r} is outside 0..1"
            )
        size = artist.get("size")
        if size is not None and kind == "scatter" and float(size) <= 0.0:
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"size {size!r} must be greater than 0"
            )
        edge_width = artist.get("edgeWidth")
        if edge_width is not None and float(edge_width) < 0.0:
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"edgeWidth {edge_width!r} must not be negative"
            )
        missing_marker = artist.get("missingMarker")
        if missing_marker is not None and missing_marker not in ("cross", "none"):
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"has unknown missingMarker {missing_marker!r}; expected cross or none"
            )
        draw_style = artist.get("drawStyle")
        if draw_style is not None and draw_style not in ("straight", "stepsPre", "stepsPost", "stepsMid"):
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"has unknown drawStyle {draw_style!r}; expected straight, stepsPre, stepsPost or stepsMid"
            )
        linewidth = artist.get("linewidth")
        if linewidth is not None and not float(linewidth) > 0.0:
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"linewidth {linewidth!r} must be greater than 0"
            )
        marker = artist.get("marker")
        if marker is not None and kind in ("line", "scatter") and marker not in _VALID_MARKERS:
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"has an unsupported marker {marker!r}; expected one of {_VALID_MARKERS}"
            )
        linestyle = artist.get("linestyle")
        if linestyle is not None and kind == "line" and linestyle not in _VALID_LINESTYLES:
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"has an unsupported linestyle {linestyle!r}; expected one of {_VALID_LINESTYLES}"
            )
        if linestyle == "none" and kind == "line" and marker is None:
            raise LimelightError(
                f"FigureSpec {figure_id!r} AxesSpec {axes_spec['id']!r} artist {artist['id']!r} "
                f"has linestyle 'none' and no marker, so it would draw nothing"
            )

    def _require_placeable(self, figure_id: str, axes_spec: dict[str, Any], artist: dict[str, Any], table: Any,
                           kind: str) -> None:
        """A continuous or time axis places numbers, dates and times, and a
        size is a number: a text column there is refused, not drawn without
        the points whose text does not read as one."""
        placed = []
        if axis_data_type_kind(axes_spec["yAxis"]) != "discrete":
            placed.append(("y", refs.parse_column_ref(artist["y"])[1]))
        if axis_data_type_kind(axes_spec["xAxis"]) != "discrete":
            x_ref = artist["x"] if kind in ("scatter", "stem") else artist.get("xOverride")
            if x_ref is not None and refs.parse_column_ref(x_ref)[1] != table.x:
                placed.append(("x", refs.parse_column_ref(x_ref)[1]))
        if artist.get("sizeBy") is not None:
            placed.append(("sizeBy", refs.parse_column_ref(artist["sizeBy"])[1]))
        for field, name in placed:
            dtype = table.columns[name].dtype
            if dtype not in COORDINATE_DTYPES:
                raise self._artist_error(
                    figure_id, axes_spec, artist,
                    f"places {field} from column {name!r}, which is {dtype}; only numbers, dates and times are "
                    "placed on a continuous or time axis or sized (text is placed on a discrete axis)",
                )

    def _validate_table_view_spec(self, figure: dict[str, Any], table_view_spec: dict[str, Any]) -> None:
        dataset_id = table_view_spec["data"]
        if dataset_id not in self.dataset_arrays:
            raise LimelightError(
                f"FigureSpec {figure['id']!r} TableViewSpec {table_view_spec['id']!r} "
                f"references unknown dataset {dataset_id!r}"
            )
        row_limit = optional_field(table_view_spec, "rowLimit")
        if row_limit is not None and int(row_limit) < 1:
            raise LimelightError(
                f"FigureSpec {figure['id']!r} TableViewSpec {table_view_spec['id']!r} rowLimit must be at least 1"
            )
        columns = optional_field(table_view_spec, "columns")
        if columns is not None:
            for column in columns:
                if column not in self.dataset_arrays[dataset_id]:
                    raise LimelightError(
                        f"FigureSpec {figure['id']!r} TableViewSpec {table_view_spec['id']!r} "
                        f"references missing column {column!r} in dataset {dataset_id!r}"
                    )

        displayed_columns = set(columns) if columns is not None else self.dataset_arrays[dataset_id]
        for column_format in table_view_spec["columnFormats"]:
            column = column_format["column"]
            if column not in displayed_columns:
                raise LimelightError(
                    f"FigureSpec {figure['id']!r} TableViewSpec {table_view_spec['id']!r} "
                    f"columnFormats references column {column!r} not shown by this table view"
                )
            width = optional_field(column_format, "width")
            if isinstance(width, dict):
                value = width.get("widthMm", width.get("widthShare"))
                if value is None or not float(value) > 0:
                    raise LimelightError(
                        f"FigureSpec {figure['id']!r} TableViewSpec {table_view_spec['id']!r} "
                        f"columnFormats has a width {width!r} for column {column!r}; it must be positive"
                    )
            format_spec = optional_field(column_format, "format")
            if format_spec is not None:
                try:
                    format(0.0, format_spec)
                except ValueError:
                    raise LimelightError(
                        f"FigureSpec {figure['id']!r} TableViewSpec {table_view_spec['id']!r} "
                        f"columnFormats has an invalid format spec {format_spec!r} for column {column!r}"
                    )

    def _validate_map_spec(self, figure: dict[str, Any], map_spec: dict[str, Any]) -> None:
        for action in map_spec["actions"]:
            self._validate_map_action(figure, map_spec, action)

    def _validate_map_action(self, figure: dict[str, Any], map_spec: dict[str, Any], action: dict[str, Any]) -> None:
        limits = action.get("MapActionSetLimits")
        if limits is not None:
            if limits["longitudeLower"] > limits["longitudeUpper"]:
                raise LimelightError(
                    f"FigureSpec {figure['id']!r} MapSpec {map_spec['id']!r} longitude lower bound "
                    f"{limits['longitudeLower']!r} is greater than upper bound {limits['longitudeUpper']!r}"
                )
            if limits["latitudeLower"] > limits["latitudeUpper"]:
                raise LimelightError(
                    f"FigureSpec {figure['id']!r} MapSpec {map_spec['id']!r} latitude lower bound "
                    f"{limits['latitudeLower']!r} is greater than upper bound {limits['latitudeUpper']!r}"
                )
            return
        if "longitudeLower" in action:
            if action["longitudeLower"] > action["longitudeUpper"]:
                raise LimelightError(
                    f"FigureSpec {figure['id']!r} MapSpec {map_spec['id']!r} longitude lower bound "
                    f"{action['longitudeLower']!r} is greater than upper bound {action['longitudeUpper']!r}"
                )
            if action["latitudeLower"] > action["latitudeUpper"]:
                raise LimelightError(
                    f"FigureSpec {figure['id']!r} MapSpec {map_spec['id']!r} latitude lower bound "
                    f"{action['latitudeLower']!r} is greater than upper bound {action['latitudeUpper']!r}"
                )
            return
        scatter = action.get("MapActionAddDatasetScatter")
        if scatter is not None:
            self._validate_map_dataset_scatter(figure, map_spec, scatter)
            return
        if "longitude" in action and "latitude" in action:
            self._validate_map_dataset_scatter(figure, map_spec, action)
            return
        geojson_layer = action.get("MapActionAddGeoJsonLayer")
        if geojson_layer is not None:
            self._validate_map_geojson_layer(map_spec, geojson_layer)
            return
        if "path" in action:
            self._validate_map_geojson_layer(map_spec, action)
            return
        raise LimelightError(f"MapSpec {map_spec['id']!r} has unknown MapAction payload {action!r}")

    def _validate_map_dataset_scatter(self, figure: dict[str, Any], map_spec: dict[str, Any], scatter: dict[str, Any]) -> None:
        for field in ("longitude", "latitude", "colorBy", "sizeBy"):
            ref = optional_field(scatter, field)
            if ref is None:
                continue
            self._require_column_ref(figure, map_spec, ref)
            dataset_id, name = refs.parse_column_ref(ref)
            dtype = self.datasets[dataset_id].table_of(name).columns[name].dtype
            if field != "colorBy" and dtype not in COORDINATE_DTYPES:
                raise LimelightError(
                    f"FigureSpec {figure['id']!r} MapSpec {map_spec['id']!r} places {field} from column {name!r}, "
                    f"which is {dtype}; a map places and sizes numbers"
                )

    def _require_column_ref(self, figure: dict[str, Any], map_spec: dict[str, Any], ref: str) -> None:
        dataset_id, array_name = refs.parse_column_ref(ref)
        if dataset_id not in self.dataset_arrays:
            raise LimelightError(f"FigureSpec {figure['id']!r} MapSpec {map_spec['id']!r} references unknown dataset {dataset_id!r}")
        if array_name not in self.dataset_arrays[dataset_id]:
            raise LimelightError(
                f"FigureSpec {figure['id']!r} MapSpec {map_spec['id']!r} "
                f"references missing array {array_name!r} in dataset {dataset_id!r}"
            )

    def _validate_map_geojson_layer(self, map_spec: dict[str, Any], layer: dict[str, Any]) -> None:
        self._require_safe_package_path(
            layer["path"],
            f"MapSpec {map_spec['id']!r} GeoJSON layer {layer['id']!r} path",
        )
        alpha = optional_field(layer, "alpha")
        if alpha is not None and not 0.0 <= alpha <= 1.0:
            raise LimelightError(f"MapSpec {map_spec['id']!r} GeoJSON layer {layer['id']!r} alpha {alpha!r} is outside 0..1")

    def _validate_axis_limit(self, axes_spec: dict[str, Any], limit: dict[str, Any]) -> None:
        shape = axis_limit_shape(limit)
        axis_spec = axes_spec["xAxis"] if shape.axis == "x" else axes_spec["yAxis"]
        axis_kind = axis_data_type_kind(axis_spec)
        if axis_kind != shape.kind:
            raise LimelightError(
                f"AxesSpec {axes_spec['id']!r} uses {shape.kind} {shape.axis}-axis limit "
                f"on {axis_kind} axis {axis_spec['id']!r}"
            )

    def _validate_axes_decorator(self, axes_spec: dict[str, Any], decorator: dict[str, Any]) -> None:
        annotation = decorator.get("AxesDecoratorAnnotation")
        if annotation is not None:
            arrow = annotation["arrow"]
            arrow["start"]["x"]
            arrow["start"]["y"]
            arrow["end"]["x"]
            arrow["end"]["y"]
            self._validate_annotation_color(axes_spec, annotation)
            return
        if "arrow" in decorator:
            arrow = decorator["arrow"]
            arrow["start"]["x"]
            arrow["start"]["y"]
            arrow["end"]["x"]
            arrow["end"]["y"]
            self._validate_annotation_color(axes_spec, decorator)
            return
        rect = decorator.get("AxesDecoratorRect")
        if rect is None and "xLimit" in decorator and "yLimit" in decorator:
            rect = decorator
        if rect is not None:
            self._validate_rect_decorator(axes_spec, rect)
            return
        vspan = decorator.get("AxesDecoratorVSpan")
        if vspan is None and "xLimit" in decorator and "yLimit" not in decorator:
            vspan = decorator
        if vspan is not None:
            shape = axis_limit_shape(vspan["xLimit"])
            if shape.axis != "x":
                raise LimelightError(f"AxesSpec {axes_spec['id']!r} AxesDecoratorVSpan must use an x-axis AxisLimit")
            self._validate_axis_limit(axes_spec, vspan["xLimit"])
            self._validate_decorator_style(axes_spec, vspan, "AxesDecoratorVSpan")
            return
        hspan = decorator.get("AxesDecoratorHSpan")
        if hspan is None and "yLimit" in decorator and "xLimit" not in decorator:
            hspan = decorator
        if hspan is not None:
            shape = axis_limit_shape(hspan["yLimit"])
            if shape.axis != "y":
                raise LimelightError(f"AxesSpec {axes_spec['id']!r} AxesDecoratorHSpan must use a y-axis AxisLimit")
            self._validate_axis_limit(axes_spec, hspan["yLimit"])
            self._validate_decorator_style(axes_spec, hspan, "AxesDecoratorHSpan")
            return
        raise LimelightError(f"AxesSpec {axes_spec['id']!r} has unknown AxesDecorator payload {decorator!r}")

    def _validate_decorator_style(self, axes_spec: dict[str, Any], decorator: dict[str, Any], kind: str) -> None:
        color = optional_field(decorator, "color")
        if color is not None and not is_color_like(color):
            raise LimelightError(f"AxesSpec {axes_spec['id']!r} {kind} has an invalid color {color!r}")
        alpha = optional_field(decorator, "alpha")
        if alpha is not None and not 0.0 <= float(alpha) <= 1.0:
            raise LimelightError(f"AxesSpec {axes_spec['id']!r} {kind} alpha {alpha!r} is not within 0..1")
        linewidth = optional_field(decorator, "linewidth")
        if linewidth is not None and float(linewidth) <= 0.0:
            raise LimelightError(f"AxesSpec {axes_spec['id']!r} {kind} linewidth {linewidth!r} must be positive")

    def _validate_rect_decorator(self, axes_spec: dict[str, Any], rect: dict[str, Any]) -> None:
        for axis, key in (("x", "xLimit"), ("y", "yLimit")):
            limit = rect[key]
            shape = axis_limit_shape(limit)
            if shape.axis != axis:
                raise LimelightError(
                    f"AxesSpec {axes_spec['id']!r} AxesDecoratorRect {key} must be a {axis}-axis AxisLimit"
                )
            self._validate_axis_limit(axes_spec, limit)
            # A VSpan collapses equal bounds into a marker line; a box with no
            # width or height is just a mistake.
            bounds = (limit.get(f"{axis}Lower"), limit.get(f"{axis}Upper"))
            if shape.kind != "continuous":
                bounds = (limit.get(f"{axis}Start"), limit.get(f"{axis}End"))
            if bounds[0] == bounds[1]:
                raise LimelightError(
                    f"AxesSpec {axes_spec['id']!r} AxesDecoratorRect {key} has equal bounds {bounds[0]!r}"
                )
        color = optional_field(rect, "color")
        if color is not None and not is_color_like(color):
            raise LimelightError(f"AxesSpec {axes_spec['id']!r} AxesDecoratorRect has an invalid color {color!r}")
        alpha = optional_field(rect, "alpha")
        if alpha is not None and not 0.0 <= float(alpha) <= 1.0:
            raise LimelightError(f"AxesSpec {axes_spec['id']!r} AxesDecoratorRect alpha {alpha!r} is not within 0..1")

    def _validate_annotation_color(self, axes_spec: dict[str, Any], annotation: dict[str, Any]) -> None:
        color = optional_field(annotation, "color")
        if color is not None and not is_color_like(color):
            raise LimelightError(
                f"AxesSpec {axes_spec['id']!r} AxesDecoratorAnnotation has an invalid color {color!r}"
            )

    def _validate_control(self, form_spec: dict[str, Any], control: dict[str, Any]) -> None:
        if "controlParameter" not in control:
            raise LimelightError(f"FormSpec {form_spec['id']!r} has unsupported control payload {control!r}")
        self._require_renderable_control_parameter(control["controlParameter"], f"FormSpec {form_spec['id']!r} control {control['id']!r}")

    def _require_safe_package_path(self, path: str, context: str) -> None:
        """Every path in a manifest names a file inside the package."""

        if not path:
            raise LimelightError(f"{context} must not be empty")
        if path.startswith("/") or "\\" in path:
            raise LimelightError(f"{context} {path!r} must be a relative POSIX path")
        if any(part in {"", "."} for part in path.split("/")):
            raise LimelightError(f"{context} {path!r} contains an empty or current-directory segment")
        if ".." in path.split("/"):
            raise LimelightError(f"{context} {path!r} must not escape the package root")

    def _validate_assets(self) -> None:
        paths: dict[str, str] = {}
        for asset in self.manifest.get("assets") or []:
            asset_id = asset["id"]
            self._require_safe_package_path(asset["path"], f"ImageAsset {asset_id!r} path")
            image_paths = [(asset["path"], "image")]
            derivation = optional_field(asset, "derivedFrom")
            source_is_svg = derivation is not None and derivation["sourceName"].lower().endswith(".svg")
            # An image from an SVG ships the SVG too, for the PDF export to place.
            other_paths = [fingerprint["path"] for fingerprint in asset["fileFingerprints"] if fingerprint["path"] != asset["path"]]
            if source_is_svg and (len(other_paths) != 1 or not other_paths[0].lower().endswith(".svg")):
                raise LimelightError(f"ImageAsset {asset_id!r} derived from SVG needs exactly one SVG to print")
            if not source_is_svg and other_paths:
                raise LimelightError(f"ImageAsset {asset_id!r} has an unsupported extra file {other_paths[0]!r}")
            for other_path in other_paths:
                self._require_safe_package_path(other_path, f"ImageAsset {asset_id!r} file fingerprint path")
                image_paths.append((other_path, "SVG to print"))
            for asset_path, asset_path_kind in image_paths:
                claimed_path = paths.get(asset_path)
                if claimed_path is not None:
                    raise LimelightError(
                        f"ImageAsset {asset_id!r} {asset_path_kind} and {claimed_path!r} both claim path {asset_path!r}"
                    )
                paths[asset_path] = asset_id
        # Code tokens came after images; a package without them has none.
        for tokens in self.manifest.get("codeTokens") or []:
            self._require_safe_package_path(tokens["path"], f"CodeTokens {tokens['id']!r} path")
            claimed_path = paths.get(tokens["path"])
            if claimed_path is not None:
                raise LimelightError(f"CodeTokens {tokens['id']!r} and {claimed_path!r} both claim path {tokens['path']!r}")
            paths[tokens["path"]] = tokens["id"]

    def _validate_story(self) -> None:
        story = self.manifest["story"]
        self._require_safe_package_path(story["documentPath"], "Story documentPath")
        if story["format"] != "markdown":
            raise LimelightError(f"Unsupported StoryFormat {story['format']!r}")

    def _validate_figure_view(self, figure_view: dict[str, Any]) -> None:
        figure_id = figure_view["ref"]
        if figure_id not in self.figures:
            raise LimelightError(f"FigureView {figure_view['id']!r} references unknown FigureSpec {figure_id!r}")
        for action_binding in figure_view["actions"]:
            axes_ref = action_binding["ref"]
            if axes_ref not in self.axes_specs:
                raise LimelightError(f"FigureView {figure_view['id']!r} references unknown AxesSpec {axes_ref!r}")
            self._validate_axes_action(figure_id, self.axes_specs[axes_ref], action_binding["action"])

    def _require_text_control_parameter(self, control_parameter_id: str, context: str) -> None:
        control_parameter = self.control_parameters.get(control_parameter_id)
        if control_parameter is None:
            raise LimelightError(f"{context} references unknown control parameter {control_parameter_id!r}")
        if control_parameter_data_type_kind(control_parameter) != "discrete":
            raise LimelightError(f"{context} references non-discrete control parameter {control_parameter_id!r}")

    def _require_renderable_control_parameter(self, control_parameter_id: str, context: str) -> None:
        control_parameter = self.control_parameters.get(control_parameter_id)
        if control_parameter is None:
            raise LimelightError(f"{context} references unknown control parameter {control_parameter_id!r}")
        kind = control_parameter_data_type_kind(control_parameter)
        if kind not in ("discrete", "integer", "float"):
            raise LimelightError(f"{context} references unsupported control parameter kind {kind!r}")
