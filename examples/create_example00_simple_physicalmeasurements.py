"""Build example00_simple_physicalmeasurements's report without Snakemake.

The example itself is the folder `example00_simple_physicalmeasurements/`: a Snakefile with
a rule that writes the package, its manifest by hand. This
runs the same steps, in order, and copies the report to `_build/examples/`
like every other example's.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "example00_simple_physicalmeasurements"

STEPS = [
    "build_report.py",
]


def main() -> None:
    for step in STEPS:
        subprocess.run([sys.executable, step], cwd=EXAMPLE, check=True, stdout=subprocess.DEVNULL)
    output = ROOT / "_build" / "examples" / "example00-simple-physicalmeasurements.llf"
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(EXAMPLE / "_build" / "report.llf", output)
    print(output)


if __name__ == "__main__":
    main()
