"""What the build steps of this example share: where things are.

Every step runs from this folder (each calls `step(__file__)` first), so the
paths here are relative to it; the paths a dataset's .ssrec records are
relative to the .ssrec.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

# Generated once, outside _build, so `scons -c` leaves it.
SERIES = "_generated/bigseries.h5"
SERIES_PACKAGE = "_build/data/bigseries.ssrec"
FIGURE_PACKAGE = "_build/figures/largedataset.pfig"
