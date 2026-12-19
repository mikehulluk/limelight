"""limelight's one rule for errors.

- A bad argument to a builder, to an `add_*` method or to any other call is
  a `ValueError` or `TypeError`, raised at the call.
- A bad package, project or file, and anything found wrong while writing or
  reading one, is a `LimelightError`, or one of its subclasses: each module
  that finds a kind of problem says which (`ManifestError`,
  `FigurePackageError`, `ImageConversionError`, `PdfExportError`, ...).
"""

from __future__ import annotations


class LimelightError(Exception):
    """A package, project or file that is not right, found while writing or
    reading it."""


__all__ = ["LimelightError"]
