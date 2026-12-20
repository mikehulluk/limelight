"""Building Limelight reports: what a report's build scripts use.

The names here come from their modules: the report (`limelight.project`),
figures built in Python (`limelight.builders`), what a report packages
besides (`limelight.assets`) and datasets (`limelight.datasets`). Reading
a package is `limelight.reader`, signing `limelight.signing`, and the
manifest's own types `limelight.manifest`. Figure packages are the `.figo`
format, the `figo` package's; a figure's artists, axes, tables, maps,
sizes and forms are figo's own classes (`figo.Line`,
`figo.ContinuousAxis`, `figo.Table`, ...). Capturing a figure from
matplotlib and drawing one are `figo.mpl`'s: `mpl_subplots`, `mpl_capture`
and the `Capturing*` classes here are its own, under the names a report
script has always used; datasets, views, decorations and control
parameters are its too (`figo.mpl.data`, `figo.mpl.build`).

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
    # Figures captured from matplotlib: figo.mpl's, under limelight's names
    "mpl_capture": ("figo.mpl", None),
    "mpl_subplots": ("figo.mpl", "subplots"),
    "CapturingFigure": ("figo.mpl", "CapturingFigure"),
    "CapturingAxes": ("figo.mpl", "CapturingAxes"),
    "CapturingDataset": ("figo.mpl", "CapturingDataset"),
    "MplCaptureWarning": ("figo.mpl", "CaptureWarning"),
    # Figures written with the builders: figo's model, in limelight's panels and figures
    "Figure": (".builders", "Figure"),
    "FigureContext": (".builders", "FigureContext"),
    "Panel": (".builders", "Panel"),
    "ViewBuilder": ("figo.mpl.build", "ViewBuilder"),
    "vline": ("figo.mpl.build", "vline"),
    "hline": ("figo.mpl.build", "hline"),
    "vspan": ("figo.mpl.build", "vspan"),
    "hspan": ("figo.mpl.build", "hspan"),
    "shade": ("figo.mpl.build", "shade"),
    "arrow": ("figo.mpl.build", "arrow"),
    "read_figure_package": (".figure_package", "read_figure_package"),
    "FigurePackageError": (".figure_package", "FigurePackageError"),
    # Controls
    "ControlParameter": ("figo.mpl.build", "ControlParameter"),
    "TextOption": ("figo.mpl.build", "TextOption"),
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
