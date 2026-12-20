"""What the build steps of this example share: where things are.

Every step runs from this folder (each calls `step(__file__)` first), so the
paths here are relative to it; the paths a dataset's .ssrec records are
relative to the .ssrec - which is what lets the folder be moved or checked
out elsewhere.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

RAW = "raw/readings.csv"
SERIES = "_build/data/series.h5"
READINGS_PACKAGE = "_build/data/readings.ssrec"
TRACE_PACKAGE = "_build/figures/trace.figo"
SCATTER_PACKAGE = "_build/figures/scatter.figo"
FIGURE_PACKAGES = [TRACE_PACKAGE, SCATTER_PACKAGE]
