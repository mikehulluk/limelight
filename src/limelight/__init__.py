"""Building Limelight reports: what a report's build scripts use.

The rest is in its module: reading a package (`limelight.reader`), signing
(`limelight.signing`), and the manifest's own types, which the builders here
make (`limelight.writer`). Figure packages are the `.pfig` format, the
`pfig` package's (`limelight.figure_package` writes and adds them); a
figure's artists, axes, tables, maps, sizes and forms are pfig's own
classes (`pfig.Line`, `pfig.ContinuousAxis`, `pfig.Table`, ...).

Each name is imported when first used, so importing a part of limelight
that needs no matplotlib (the format, reading a package) does not load it.
"""

from __future__ import annotations

import importlib
from typing import Any

# Each name, and the module (and the name in it) it comes from; a module itself when None.
_EXPORTS: dict[str, tuple[str, str | None]] = {
    # The report
    "LimelightProject": (".writer", "LimelightProject"),
    "LimelightError": (".errors", "LimelightError"),
    "MetadataEntry": (".manifest", "MetadataEntry"),
    "PageGeometry": (".geometry", "PageGeometry"),
    "StorySpacing": (".geometry", "StorySpacing"),
    "FrontMatter": (".manifest", "FrontMatter"),
    "Typography": (".typography", "Typography"),
    "TextStyle": (".typography", "TextStyle"),
    "SyntaxStyle": (".typography", "SyntaxStyle"),
    "Font": (".writer", "Font"),
    "BundledFontFace": (".writer", "BundledFontFace"),
    # Data
    "csv_dataset": (".datasets", "csv_dataset"),
    "hdf_dataset": (".datasets", "hdf_dataset"),
    "column": (".datasets", "column"),
    "hdf_column": (".datasets", "hdf_column"),
    "SourceProvenance": (".writer", "SourceProvenance"),
    "StatusCode": ("seriessource", "StatusCode"),
    "summary_statistics": (".writer", "summary_statistics"),
    "Dataset": (".datasets", "Dataset"),
    "read_dataset": (".datasets", "read_dataset"),
    "write_dataset": (".datasets", "write_dataset"),
    # Figures captured from matplotlib
    "mpl_capture": (".mpl_capture", None),
    "mpl_subplots": (".mpl_capture", "mpl_subplots"),
    "CapturingFigure": (".mpl_capture", "CapturingFigure"),
    "CapturingAxes": (".mpl_capture", "CapturingAxes"),
    "CapturingDataset": (".mpl_capture", "CapturingDataset"),
    "MplCaptureWarning": (".mpl_capture", "MplCaptureWarning"),
    # Figures written with the builders: pfig's model, in limelight's panels and figures
    "Figure": (".writer", "Figure"),
    "FigureContext": (".writer", "FigureContext"),
    "Panel": (".writer", "Panel"),
    "ViewBuilder": (".writer", "ViewBuilder"),
    "vline": (".writer", "vline"),
    "hline": (".writer", "hline"),
    "vspan": (".writer", "vspan"),
    "hspan": (".writer", "hspan"),
    "shade": (".writer", "shade"),
    "arrow": (".writer", "arrow"),
    "read_figure_package": (".figure_package", "read_figure_package"),
    "FigurePackageError": (".figure_package", "FigurePackageError"),
    # Controls
    "ControlParameter": (".writer", "ControlParameter"),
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


__all__ = list(_EXPORTS)
