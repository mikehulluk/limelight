"""What the build steps of this example share: where things are.

Every step runs from this folder (each script changes into it first), so the
paths here are relative to it, and so are the local paths the packages
record.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

SERIES = "_build/data/bigseries.h5"
SERIES_PACKAGE = "_build/data/bigseries.lldsf.local"
FIGURE_PACKAGE = "_build/figures/largedataset.pfigf"
REPORT = "_build/report.llf.local"


def run_here() -> None:
    """Work from this folder, wherever the step was started from."""
    os.chdir(HERE)
