"""What the build steps of this example share: where things are.

Every step runs from this folder (each calls `run_here(__file__)` first), so the
paths here are relative to it.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

DATA = "_build/data"
FIGURES = "_build/figures"
REPORT = "_build/report.limelight"

DATASETS = [
    "population-simulation",
    "prey-summary-stats",
    "noisy-population-simulation",
    "pulse-input-constant-state",
    "large-pulse-input-constant-state",
]


def dataset_package(dataset_id: str) -> str:
    return f"{DATA}/{dataset_id}.llds"


def figure_package(figure_id: str) -> str:
    return f"{FIGURES}/{figure_id}.pfig"
