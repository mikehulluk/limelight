"""Building Limelight reports: what a report's build scripts use.

The rest is in its module: reading a package (`limelight.reader`), signing
(`limelight.signing`), and the manifest's own types, which the builders here
make (`limelight.writer`).
"""

from .reader import LimelightError
from .remote_files import RemoteFile

# `mpl_capture` is the module (`mpl_capture.subplots()`, `mpl_capture.capture()`,
# as its docstrings write them); `mpl_subplots` is its `subplots`, for short.
from . import mpl_capture
from .mpl_capture import CapturingAxes, CapturingDataset, CapturingFigure, MplCaptureWarning
from .mpl_capture import subplots as mpl_subplots
from .figure_package import FigurePackageError, read_figure_package
from .dataset_package import DatasetPackage, DatasetPackageError, read_dataset_package, write_dataset_package
from .typography import SyntaxStyle, TextStyle, Typography
from .writer import (
    AxisDataType,
    BundledFontFace,
    CellStyleRule,
    ColumnFormat,
    ColumnWidth,
    ControlParameter,
    ControlParameterDataType,
    DropdownCtrlSpec,
    EpochOffset,
    Figure,
    FigureContext,
    FigureSize,
    Font,
    FormSpec,
    FrontMatter,
    ImageWidth,
    Index,
    LimelightProject,
    LineArtist,
    MapSpec,
    MetadataEntry,
    PageGeometry,
    Panel,
    PlotArrow,
    ScatterArtist,
    SliderCtrlSpec,
    SourceProvenance,
    StatusCode,
    StemArtist,
    StorySpacing,
    TableViewSpec,
    TextControlParameterMatch,
    TextOption,
    TimeSeriesArtist,
    array,
    csv_dataset,
    figure_view_builder,
    hdf_array,
    hdf_dataset,
    map_action_add_dataset_scatter,
    map_action_add_geojson_layer,
    map_action_set_limits,
    summary_statistics,
)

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
    "Index",
    "EpochOffset",
    "AxisDataType",
    "SourceProvenance",
    "StatusCode",
    "RemoteFile",
    "summary_statistics",
    "write_dataset_package",
    "read_dataset_package",
    "DatasetPackage",
    "DatasetPackageError",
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
