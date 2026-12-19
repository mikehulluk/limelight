"""`verify`'s checks of a manifest against itself, its datasets and its figures.

A project's figures are pfig's documents (`figures/<id>.json`, read by
`LimelightPackage.figures`): their rules are the `.pfig` format's, and each
is `pfig.check`ed against the project's datasets here. What a project holds
beyond one figure (views and parameters across its figures, metadata,
assets, the story, fonts) is checked here too.
"""

from __future__ import annotations

from typing import Any

import pfig
import seriessource as ss

from .metadata import METADATA_TYPES, MetadataError, parse_metadata_value
from .reader import LimelightError
from .typography import validate_fonts_and_typography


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


def validate_manifest_semantics(manifest: dict[str, Any], datasets: dict[str, Any],
                                figures: dict[str, pfig.FigurePackage]) -> None:
    """Checks the manifest against itself, its `datasets` (seriessource
    `RecordingSpec`s by id, as `LimelightPackage.datasets()` loads them) and
    its `figures` (as `LimelightPackage.figures()` reads them)."""
    validator = _SemanticValidator(manifest, datasets, figures)
    validator.validate()


def control_parameter_data_type_kind(control_parameter: dict[str, Any]) -> str:
    data_type = control_parameter["dataType"]
    if "options" in data_type:
        return "discrete"
    if "integerDefault" in data_type:
        return "integer"
    if "floatDefault" in data_type:
        return "float"
    raise LimelightError(f"ControlParameter {control_parameter['id']!r} has unknown dataType payload {data_type!r}")


def control_parameter_default_min_max(data_type: dict[str, Any], kind: str) -> tuple[Any, Any, Any]:
    return data_type[f"{kind}Default"], data_type[f"{kind}Min"], data_type[f"{kind}Max"]


def check_control_parameter(control_parameter: dict[str, Any]) -> None:
    """A control parameter's declaration, as the manifest reads it, is sound;
    LimelightError if not. The one check, for the writer and the reader."""

    name = control_parameter["id"]
    data_type = control_parameter["dataType"]
    kind = control_parameter_data_type_kind(control_parameter)
    if kind == "discrete":
        values = [option["value"] for option in data_type["options"]]
        if not values:
            raise LimelightError(f"Discrete control parameter {name!r} must declare at least one option")
        repeated = sorted({value for value in values if values.count(value) > 1})
        if repeated:
            raise LimelightError(f"Discrete control parameter {name!r} repeats option value {repeated[0]!r}")
        default = data_type.get("default")
        if default is not None and default not in values:
            raise LimelightError(f"Discrete control parameter {name!r} default {default!r} is not an option")
        return
    default, minimum, maximum = control_parameter_default_min_max(data_type, kind)
    if None in (default, minimum, maximum):
        raise LimelightError(f"ControlParameter {name!r} needs a default, a min and a max: a slider steps between them")
    if minimum > maximum:
        raise LimelightError(f"ControlParameter {name!r} min {minimum!r} is greater than max {maximum!r}")
    if not minimum <= default <= maximum:
        raise LimelightError(f"ControlParameter {name!r} default {default!r} is outside min..max ({minimum!r}..{maximum!r})")


def optional_field(record: dict[str, Any], field: str) -> Any | None:
    return record[field] if field in record else None


class _SemanticValidator:
    def __init__(self, manifest: dict[str, Any], datasets: dict[str, Any],
                 figures: dict[str, pfig.FigurePackage]) -> None:
        self.manifest = manifest
        self.datasets = datasets
        self.figures = figures

    def validate(self) -> None:
        self._validate_metadata()
        self._require_unique_ids("ImageAsset", self.manifest["assets"])
        self._require_unique_ids("CodeTokens", self.manifest["codeTokens"])
        self._validate_figures()
        self._validate_assets()
        self._validate_story()
        validate_fonts_and_typography(self.manifest)

    def _validate_metadata(self) -> None:
        seen: set[str] = set()
        for entry in self.manifest["metadata"]:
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

    def _validate_figures(self) -> None:
        """Each figure against the datasets (pfig's rules); across figures,
        one view of each id (the story names a view by it) and one
        parameter of each id (every figure that uses it shares its value)."""
        views: dict[str, str] = {}
        parameters: dict[str, tuple[str, pfig.Parameter]] = {}
        for figure_id, package in self.figures.items():
            try:
                pfig.check(package, self.datasets)
            except pfig.Error as error:
                raise LimelightError(f"figure {figure_id!r}: {error}") from None
            for view in package.views:
                if view.id in views:
                    raise LimelightError(f"figures {views[view.id]!r} and {figure_id!r} both have a view {view.id!r}")
                views[view.id] = figure_id
            for parameter in package.parameters:
                found = parameters.setdefault(parameter.id, (figure_id, parameter))
                if found[1] != parameter:
                    raise LimelightError(f"figures {found[0]!r} and {figure_id!r} use different control parameters "
                                         f"called {parameter.id!r}; a parameter is one value every figure using it "
                                         "shares")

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
        for asset in self.manifest["assets"]:
            asset_id = asset["id"]
            self._require_safe_package_path(asset["path"], f"ImageAsset {asset_id!r} path")
            image_paths = [(asset["path"], "image")]
            # An image from an SVG ships the SVG too, for the PDF export to place.
            svg_path = asset.get("svgPath")
            if svg_path is not None:
                if not svg_path.lower().endswith(".svg"):
                    raise LimelightError(f"ImageAsset {asset_id!r} svgPath {svg_path!r} is not an .svg file")
                self._require_safe_package_path(svg_path, f"ImageAsset {asset_id!r} svgPath")
                image_paths.append((svg_path, "SVG to print"))
            for asset_path, asset_path_kind in image_paths:
                claimed_path = paths.get(asset_path)
                if claimed_path is not None:
                    raise LimelightError(
                        f"ImageAsset {asset_id!r} {asset_path_kind} and {claimed_path!r} both claim path {asset_path!r}"
                    )
                paths[asset_path] = asset_id
        # Code tokens came after images; a package without them has none.
        for tokens in self.manifest["codeTokens"]:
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
