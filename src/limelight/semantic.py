"""`verify`'s checks of a manifest against itself and its datasets.

A figure's rules are the `.pfig` format's, checked by pfig: each figure is
turned into pfig's model (`pfig_adapter.to_pfig`, as writing a figure
package does) with the views of it, and `pfig.check`ed against the
datasets. What a project holds beyond the format (GeoJSON map layers, time
parameters, metadata, assets, the story, fonts) is checked here.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Iterable

import pfig
import seriessource as ss

from . import pfig_adapter
from .metadata import METADATA_TYPES, MetadataError, parse_metadata_value
from .reader import LimelightError
from .typography import validate_fonts_and_typography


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


class _SemanticValidator:
    def __init__(self, manifest: dict[str, Any], datasets: dict[str, Any]) -> None:
        self.manifest = manifest
        self.control_parameters = {control_parameter["id"]: control_parameter for control_parameter in manifest["controlParameters"]}
        self.datasets = datasets
        self.figures = {figure["id"]: figure for figure in manifest["figures"]}
        self.figure_views = {figure_view["id"]: figure_view for figure_view in manifest["figureViews"]}

    def validate(self) -> None:
        self._validate_metadata()
        self._require_unique_ids("ControlParameter", self.manifest["controlParameters"])
        self._require_unique_ids("FigureSpec", self.manifest["figures"])
        self._require_unique_ids("FigureView", self.manifest["figureViews"])
        self._require_unique_ids("ImageAsset", self.manifest.get("assets") or [])
        self._require_unique_ids("CodeTokens", self.manifest.get("codeTokens") or [])
        self._validate_control_parameters()
        self._require_unique_axes_ids()
        self._validate_figures()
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

    def _require_unique_axes_ids(self) -> None:
        """A view names a panel by its AxesSpec id, and the viewer an axis by its AxisSpec id: each is unique."""
        seen_axes: set[str] = set()
        seen_axis: set[str] = set()
        for figure in self.manifest["figures"]:
            for axes_spec in figure["axesSpecs"]:
                if axes_spec["id"] in seen_axes:
                    raise LimelightError(f"AxesSpec id {axes_spec['id']!r} is declared more than once")
                seen_axes.add(axes_spec["id"])
                for axis_name in ("xAxis", "yAxis"):
                    axis_id = axes_spec[axis_name]["id"]
                    if axis_id in seen_axis:
                        raise LimelightError(f"AxisSpec id {axis_id!r} is declared more than once")
                    seen_axis.add(axis_id)

    def _validate_control_parameters(self) -> None:
        for control_parameter in self.manifest["controlParameters"]:
            kind = control_parameter_data_type_kind(control_parameter)
            data_type = control_parameter_data_type_payload(control_parameter)
            if kind == "discrete":
                self._validate_discrete_control_parameter(control_parameter, data_type)
            else:
                self._validate_bounded_control_parameter(control_parameter, data_type, kind)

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

    def _validate_figures(self) -> None:
        views: dict[str, list[dict[str, Any]]] = {}
        for figure_view in self.manifest["figureViews"]:
            if figure_view["ref"] not in self.figures:
                raise LimelightError(
                    f"FigureView {figure_view['id']!r} references unknown FigureSpec {figure_view['ref']!r}"
                )
            views.setdefault(figure_view["ref"], []).append(figure_view)
        for figure in self.manifest["figures"]:
            try:
                package = pfig_adapter.to_pfig(figure, views.get(figure["id"], []), self.control_parameters,
                                               self.datasets, held=self.datasets, strict=False)
                pfig.check(package, self.datasets)
            except (pfig.Error, pfig_adapter.AdapterError) as error:
                raise LimelightError(f"FigureSpec {figure['id']!r}: {error}") from None
            for map_spec in figure["mapSpecs"]:
                for action in map_spec["actions"]:
                    layer = action.get("MapActionAddGeoJsonLayer", action)
                    if "path" in layer:
                        self._validate_map_geojson_layer(map_spec, layer)

    def _validate_map_geojson_layer(self, map_spec: dict[str, Any], layer: dict[str, Any]) -> None:
        self._require_safe_package_path(
            layer["path"],
            f"MapSpec {map_spec['id']!r} GeoJSON layer {layer['id']!r} path",
        )
        alpha = optional_field(layer, "alpha")
        if alpha is not None and not 0.0 <= alpha <= 1.0:
            raise LimelightError(f"MapSpec {map_spec['id']!r} GeoJSON layer {layer['id']!r} alpha {alpha!r} is outside 0..1")
        for name in ("fill", "stroke"):
            color = optional_field(layer, name)
            if color is not None and not ss.is_color(color):
                raise LimelightError(f"MapSpec {map_spec['id']!r} GeoJSON layer {layer['id']!r} has an invalid {name} "
                                     f"{color!r}: #rrggbb, #rrggbbaa or a CSS colour name")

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
