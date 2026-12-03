"""What the build steps of this example share: where things are.

Every step runs from this folder (each script changes into it first), so the
paths here are relative to it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

from limelight import ControlParameter  # noqa: E402  (after the path above)

DATA = "_build/data"
FIGURES = "_build/figures"
REPORT = "_build/report.limelight"

# The datasets the data step writes, each a dataset package, by id.
DATASETS = ["damped-oscillations", "depth-measurements", "region-mean-temperature", "monthly-revenue"]
# Every figure, each a figure package of its own, in the gallery's order. Each
# package's one view has the figure's id, which is what the story places: by
# default, or for the revenue figure, given with its dates.
FIGURE_IDS = [
    "explicit-styling",
    "continuous-color-by",
    "categorical-color-by",
    "discrete-region-axis",
    "discrete-event-axis",
    "monthly-revenue-over-time",
]

REGIONS = ["North", "South", "East", "West"]
# The dropdown on the first figure sets this; its figure package carries it to the report.
HIGHLIGHT_REGION = ControlParameter.discrete(
    id="highlight-region",
    label="Highlighted region",
    options=[(region, region) for region in REGIONS],
    default=REGIONS[0],
)


def dataset_package(dataset_id: str) -> str:
    return f"{DATA}/{dataset_id}.llds"


def figure_package(figure_id: str) -> str:
    return f"{FIGURES}/{figure_id}.pfig"


def run_here() -> None:
    """Work from this folder, wherever the step was started from."""
    os.chdir(HERE)


def report_output() -> str:
    """Where the report step writes its bundle: the path the build gives it, else REPORT."""
    return sys.argv[1] if len(sys.argv) > 1 else REPORT
