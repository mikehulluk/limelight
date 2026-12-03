"""Build example01_lotka_volterra's report without Snakemake.

The example itself is the folder `example01_lotka_volterra/`: a Snakefile
with a rule for the simulations, one per figure and one for the report. This
runs the same steps, in order, and copies the report to `_build/examples/`
like every other example's.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "example01_lotka_volterra"

STEPS = [
    "build_data.py",
    "build_figure_populations.py",
    "build_figure_phase.py",
    "build_figure_pulse_populations.py",
    "build_figure_pulse_phase.py",
    "build_figure_large_pulse_populations.py",
    "build_figure_input_phase_comparison.py",
    "build_figure_noisy_populations.py",
    "build_figure_noisy_phase.py",
    "build_report.py",
]


def main() -> None:
    for step in STEPS:
        subprocess.run([sys.executable, step], cwd=EXAMPLE, check=True, stdout=subprocess.DEVNULL)
    output = ROOT / "_build" / "examples" / "example01-lotka-volterra.llf"
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(EXAMPLE / "_build" / "report.llf", output)
    print(output)


if __name__ == "__main__":
    main()
