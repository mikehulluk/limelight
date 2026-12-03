"""Build example10_ukhprhp_timeseries's report without Snakemake.

The example itself is the folder `example10_ukhprhp_timeseries/`: a Snakefile with
a rule for the data, one per figure and one for the report. This
runs the same steps, in order, and copies the report to `_build/examples/`
like every other example's.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "example10_ukhprhp_timeseries"

STEPS = [
    "build_data.py",
    "build_figure_inflation.py",
    "build_figure_bank_rate.py",
    "build_figure_rpi.py",
    "build_report.py",
]


def main() -> None:
    for step in STEPS:
        subprocess.run([sys.executable, step], cwd=EXAMPLE, check=True, stdout=subprocess.DEVNULL)
    output = ROOT / "_build" / "examples" / "example10-ukhprhp-timeseries.llf"
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(EXAMPLE / "_build" / "report.llf", output)
    print(output)


if __name__ == "__main__":
    main()
