"""What the build steps of this example share: where things are, and the data's one description.

Every step runs from this folder (each script changes into it first), so the
paths here are relative to it, and so are the local paths the packages
record - which is what lets the folder be moved or checked out elsewhere.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

from limelight import Index, hdf_array, hdf_source  # noqa: E402

RAW = "raw/readings.csv"
SERIES = "_build/data/series.h5"
TRACE_PACKAGE = "_build/figures/trace.pfigf.local"
SCATTER_PACKAGE = "_build/figures/scatter.pfigf"
FIGURE_PACKAGES = [TRACE_PACKAGE, SCATTER_PACKAGE]
REPORT = "_build/report.llf.local"


def run_here() -> None:
    """Work from this folder, wherever the step was started from."""
    os.chdir(HERE)


def readings_source():
    """The parsed readings as an hdf source that stays where it is: a local file, not copied into each package."""
    return hdf_source(
        id="readings",
        local_path=SERIES,
        y_arrays=[
            hdf_array("temperature", "/temperature_c", label="Temperature", unit="°C"),
            hdf_array("pressure", "/pressure_kpa", label="Pressure", unit="kPa"),
        ],
        index=Index.regular_time(step_nom=60, step_denom=1, step_unit="s"),
    )
