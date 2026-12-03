"""Build example02_signal_filters' report without Snakemake.

The example itself is the folder `example02_signal_filters/`: a Snakefile
with a rule for the data, one per captured figure and one for the report.
This runs the same steps, in order, and copies the report to
`_build/examples/` like every other example's.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "example02_signal_filters"

STEPS = ["build_data.py", "build_figure_signal_components.py", "build_figure_input_bode.py", "build_report.py"]


def main() -> None:
    for step in STEPS:
        subprocess.run([sys.executable, step], cwd=EXAMPLE, check=True, stdout=subprocess.DEVNULL)
    output = ROOT / "_build" / "examples" / "example02-signal-filters.llf"
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(EXAMPLE / "_build" / "report.llf", output)
    print(output)


if __name__ == "__main__":
    main()
