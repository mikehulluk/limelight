"""What the build steps of this example share: where things are.

Every step runs from this folder (each calls `step(__file__)` first), so the
paths here are relative to it.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

DATA = "_build/data"
FIGURES = "_build/figures"

DATASETS = [
    "population-simulation",
    "prey-summary-stats",
    "noisy-population-simulation",
    "pulse-input-constant-state",
    "large-pulse-input-constant-state",
]


def dataset_path(dataset_id: str) -> str:
    return f"{DATA}/{dataset_id}.ssrec"


def figure_package(figure_id: str) -> str:
    return f"{FIGURES}/{figure_id}.pfig"
