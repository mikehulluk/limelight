"""Figure packages: one figure, compiled, in a file of its own (`.figo`, `.figof`).

A figure package is what lets each figure of a report be its own build step
(doc/design/incremental-building.md, "The figure package"). A figure script
captures its figure and writes it with `CapturingFigure.write_figo`
(figo.mpl); the report's build adds it with
`LimelightProject.add_figure_package`, which needs neither matplotlib nor
the script.

The format is figo's (the `figo` package, in the lightspeed repository;
figo/doc/figo-format.md, version 3), and so is writing one, with its preview
(`figo.mpl.write`). This module is limelight's side of reading one:
`figo.open` (which checks the package and its held data), then
`LimelightProject.add_document`, which checks it against the project's
datasets for those the figure refers to and holds the package's figure,
views and parameters as they are.
"""

from __future__ import annotations

import contextlib
import os
from typing import Any, Iterator

import figo

from .datasets import Dataset
from .package_io import PackageError

class FigurePackageError(PackageError):
    """A figure package cannot be written, or is not one that can be read."""


@contextlib.contextmanager
def _figure_errors() -> Iterator[None]:
    """What figo, or the format, refuses, refused as a FigurePackageError."""
    try:
        yield
    except FigurePackageError:
        raise
    except (figo.Error, PackageError) as error:
        raise FigurePackageError(str(error)) from None


# --- reading ----------------------------------------------------------------


def read_figure_package(path: str | os.PathLike[str]) -> figo.OpenedPackage:
    """The figure package at `path`, read and checked by `figo.open`: its
    document, its held recordings (`held`, by id) and what is drawn from
    them. A zip is read from a scratch folder, which `close()` removes; its
    held recordings read their files from there until then."""
    with _figure_errors():
        return figo.open(path)


def add_figure_package(project: Any, path: str | os.PathLike[str]) -> figo.Figure:
    """See `LimelightProject.add_figure_package`. Whatever about the package
    keeps it out of the project is a FigurePackageError."""
    opened = read_figure_package(path)
    # A zip's held recordings read their files from its scratch folder,
    # which lives as long as the package is open: as long as the recordings.
    held = [Dataset(spec, keep_alive=opened) for spec in opened.held.values()]
    try:
        return project.add_document(opened.package, held, opened.map_files)
    except ValueError as error:
        raise FigurePackageError(f"{path}: {error}") from None


__all__ = [
    "FigurePackageError",
    "add_figure_package",
    "read_figure_package",
]
