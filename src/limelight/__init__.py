"""Building Limelight reports: what a report's build scripts use.

The rest is in its module: reading a package (`limelight.reader`), signing
(`limelight.signing`), and the manifest's own types, which the builders here
make (`limelight.writer`). Figure packages are the `.pfig` format, the
`pfig` package's (`limelight.figure_package` writes and adds them).

Each name is imported when first used, so importing a part of limelight
that needs no matplotlib (the format, reading a package) does not load it.
"""

from __future__ import annotations

import importlib
from typing import Any

# Each name, and the module (and the name in it) it comes from; a module itself when None.
_EXPORTS: dict[str, tuple[str, str | None]] = {
    "LimelightProject": (".writer", "LimelightProject"),
    "LimelightError": (".reader", "LimelightError"),
    "MetadataEntry": (".writer", "MetadataEntry"),
    "PageGeometry": (".writer", "PageGeometry"),
    "StorySpacing": (".writer", "StorySpacing"),
    "FrontMatter": (".writer", "FrontMatter"),
    "ImageWidth": (".writer", "ImageWidth"),
    "Typography": (".typography", "Typography"),
    "TextStyle": (".typography", "TextStyle"),
    "SyntaxStyle": (".typography", "SyntaxStyle"),
    "Font": (".writer", "Font"),
    "BundledFontFace": (".writer", "BundledFontFace"),
    "csv_dataset": (".datasets", "csv_dataset"),
    "hdf_dataset": (".datasets", "hdf_dataset"),
    "array": (".datasets", "array"),
    "hdf_array": (".datasets", "hdf_array"),
    "AxisDataType": (".writer", "AxisDataType"),
    "SourceProvenance": (".writer", "SourceProvenance"),
    "StatusCode": ("seriessource", "StatusCode"),
    "summary_statistics": (".writer", "summary_statistics"),
    "Dataset": (".datasets", "Dataset"),
    "read_dataset": (".datasets", "read_dataset"),
    "write_dataset": (".datasets", "write_dataset"),
    "mpl_capture": (".mpl_capture", None),
    "mpl_subplots": (".mpl_capture", "subplots"),
    "CapturingFigure": (".mpl_capture", "CapturingFigure"),
    "CapturingAxes": (".mpl_capture", "CapturingAxes"),
    "CapturingDataset": (".mpl_capture", "CapturingDataset"),
    "MplCaptureWarning": (".mpl_capture", "MplCaptureWarning"),
    "Figure": (".writer", "Figure"),
    "FigureSize": (".writer", "FigureSize"),
    "FigureContext": (".writer", "FigureContext"),
    "Panel": (".writer", "Panel"),
    "LineArtist": (".writer", "LineArtist"),
    "ScatterArtist": (".writer", "ScatterArtist"),
    "StemArtist": (".writer", "StemArtist"),
    "TimeSeriesArtist": (".writer", "TimeSeriesArtist"),
    "ImageArtist": (".writer", "ImageArtist"),
    "COLORMAPS": ("pfig", "COLORMAPS"),
    "PlotArrow": (".writer", "PlotArrow"),
    "TableViewSpec": (".writer", "TableViewSpec"),
    "ColumnFormat": (".writer", "ColumnFormat"),
    "ColumnWidth": (".writer", "ColumnWidth"),
    "CellStyleRule": (".writer", "CellStyleRule"),
    "MapSpec": (".writer", "MapSpec"),
    "map_action_add_dataset_scatter": (".writer", "map_action_add_dataset_scatter"),
    "map_action_add_geojson_layer": (".writer", "map_action_add_geojson_layer"),
    "map_action_set_limits": (".writer", "map_action_set_limits"),
    "figure_view_builder": (".writer", "figure_view_builder"),
    "read_figure_package": (".figure_package", "read_figure_package"),
    "FigurePackageError": (".figure_package", "FigurePackageError"),
    "ControlParameter": (".writer", "ControlParameter"),
    "ControlParameterDataType": (".writer", "ControlParameterDataType"),
    "TextControlParameterMatch": (".writer", "TextControlParameterMatch"),
    "FormSpec": (".writer", "FormSpec"),
    "DropdownCtrlSpec": (".writer", "DropdownCtrlSpec"),
    "SliderCtrlSpec": (".writer", "SliderCtrlSpec"),
    "TextOption": (".writer", "TextOption"),
}


def __getattr__(name: str) -> Any:
    found = _EXPORTS.get(name)
    if found is None:
        raise AttributeError(f"module 'limelight' has no attribute {name!r}")
    module_name, attribute = found
    module = importlib.import_module(module_name, __name__)
    value = module if attribute is None else getattr(module, attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_EXPORTS})


__all__ = [
    # The report
    "LimelightProject",
    "LimelightError",
    "MetadataEntry",
    "PageGeometry",
    "StorySpacing",
    "FrontMatter",
    "ImageWidth",
    "Typography",
    "TextStyle",
    "SyntaxStyle",
    "Font",
    "BundledFontFace",
    # Data
    "csv_dataset",
    "hdf_dataset",
    "array",
    "hdf_array",
    "AxisDataType",
    "SourceProvenance",
    "StatusCode",
    "summary_statistics",
    "Dataset",
    "read_dataset",
    "write_dataset",
    # Figures captured from matplotlib
    "mpl_capture",
    "mpl_subplots",
    "CapturingFigure",
    "CapturingAxes",
    "CapturingDataset",
    "MplCaptureWarning",
    # Figures written with the builders
    "Figure",
    "FigureSize",
    "FigureContext",
    "Panel",
    "LineArtist",
    "ScatterArtist",
    "StemArtist",
    "TimeSeriesArtist",
    "ImageArtist",
    "COLORMAPS",
    "PlotArrow",
    "TableViewSpec",
    "ColumnFormat",
    "ColumnWidth",
    "CellStyleRule",
    "MapSpec",
    "map_action_add_dataset_scatter",
    "map_action_add_geojson_layer",
    "map_action_set_limits",
    "figure_view_builder",
    "read_figure_package",
    "FigurePackageError",
    # Controls
    "ControlParameter",
    "ControlParameterDataType",
    "TextControlParameterMatch",
    "FormSpec",
    "DropdownCtrlSpec",
    "SliderCtrlSpec",
    "TextOption",
]
