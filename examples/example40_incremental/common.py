"""What the build steps of this example share: where things are.

Every step runs from this folder (each calls `run_here(__file__)` first), so the
paths here are relative to it; the paths a dataset's .ssrec records are
relative to the .ssrec - which is what lets the folder be moved or checked
out elsewhere.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

RAW = "raw/readings.csv"
SERIES = "_build/data/series.h5"
READINGS_PACKAGE = "_build/data/readings.ssrec"
TRACE_PACKAGE = "_build/figures/trace.pfig"
SCATTER_PACKAGE = "_build/figures/scatter.pfig"
FIGURE_PACKAGES = [TRACE_PACKAGE, SCATTER_PACKAGE]
REPORT = "_build/report.limelight"
