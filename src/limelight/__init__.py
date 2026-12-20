"""Building Limelight reports: what a report's build scripts use.

The names here come from their modules: the report (`limelight.project`),
figures built in Python (`limelight.builders`), what a report packages
besides (`limelight.assets`) and datasets (`limelight.datasets`). Reading
a package is `limelight.reader`, signing `limelight.signing`, and the
manifest's own types `limelight.manifest`. Figure packages are the `.pfig`
format, the `pfig` package's; a figure's artists, axes, tables, maps,
sizes and forms are pfig's own classes (`pfig.Line`,
`pfig.ContinuousAxis`, `pfig.Table`, ...). Capturing a figure from
matplotlib and drawing one are `pfig.mpl`'s: `mpl_subplots`, `mpl_capture`
and the `Capturing*` classes here are its own, under the names a report
script has always used; datasets, views, decorations and control
parameters are its too (`pfig.mpl.data`, `pfig.mpl.build`).

Each name is imported when first used, so importing a part of limelight
that needs no matplotlib (the format, reading a package) does not load it.
"""

from __future__ import annotations

import importlib
from typing import Any

# Each name, and the module (and the name in it) it comes from; a module itself when None.
_EXPORTS: dict[str, tuple[str, str | None]] = {
    # The report
    "LimelightProject": (".project", "LimelightProject"),
    "LimelightError": (".errors", "LimelightError"),
    "MetadataEntry": (".manifest", "MetadataEntry"),
    "PageGeometry": (".geometry", "PageGeometry"),
    "StorySpacing": (".geometry", "StorySpacing"),
    "FrontMatter": (".manifest", "FrontMatter"),
    "Typography": (".typography", "Typography"),
    "TextStyle": (".typography", "TextStyle"),
    "SyntaxStyle": (".typography", "SyntaxStyle"),
    "Font": (".manifest", "Font"),
    "BundledFontFace": (".assets", "BundledFontFace"),
    # Data
    "csv_dataset": (".datasets", "csv_dataset"),
    "hdf_dataset": (".datasets", "hdf_dataset"),
    "column": (".datasets", "column"),
    "hdf_column": (".datasets", "hdf_column"),
    "SourceProvenance": (".datasets", "SourceProvenance"),
    "Dataset": (".datasets", "Dataset"),
    "read_dataset": (".datasets", "read_dataset"),
    "write_dataset": (".datasets", "write_dataset"),
    # Figures captured from matplotlib: pfig.mpl's, under limelight's names
    "mpl_capture": ("pfig.mpl", None),
    "mpl_subplots": ("pfig.mpl", "subplots"),
    "CapturingFigure": ("pfig.mpl", "CapturingFigure"),
    "CapturingAxes": ("pfig.mpl", "CapturingAxes"),
    "CapturingDataset": ("pfig.mpl", "CapturingDataset"),
    "MplCaptureWarning": ("pfig.mpl", "CaptureWarning"),
    # Figures written with the builders: pfig's model, in limelight's panels and figures
    "Figure": (".builders", "Figure"),
    "FigureContext": (".builders", "FigureContext"),
    "Panel": (".builders", "Panel"),
    "ViewBuilder": ("pfig.mpl.build", "ViewBuilder"),
    "vline": ("pfig.mpl.build", "vline"),
    "hline": ("pfig.mpl.build", "hline"),
    "vspan": ("pfig.mpl.build", "vspan"),
    "hspan": ("pfig.mpl.build", "hspan"),
    "shade": ("pfig.mpl.build", "shade"),
    "arrow": ("pfig.mpl.build", "arrow"),
    "read_figure_package": (".figure_package", "read_figure_package"),
    "FigurePackageError": (".figure_package", "FigurePackageError"),
    # Controls
    "ControlParameter": ("pfig.mpl.build", "ControlParameter"),
    "TextOption": ("pfig.mpl.build", "TextOption"),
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
