"""What the build steps of this example share: where things are.

Every step runs from this folder (each calls `step(__file__)` first), so the
paths here are relative to it.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

TEMPLATE = "logs.sstemplate"
LOGS_PACKAGE = "_build/data/logs.ssrec"
FIGURE_PACKAGE = "_build/figures/force.pfig"
