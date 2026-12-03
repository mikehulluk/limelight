"""Build example20_wiki's report without Snakemake.

The example itself is the folder `example20_wiki/`: a Snakefile with
a rule for the data and one for the report. This
runs the same steps, in order, and copies the report to `_build/examples/`
like every other example's.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "example20_wiki"

STEPS = [
    "build_data.py",
    "build_report.py",
]


def main() -> None:
    for step in STEPS:
        subprocess.run([sys.executable, step], cwd=EXAMPLE, check=True, stdout=subprocess.DEVNULL)
    output = ROOT / "_build" / "examples" / "example20-wiki.llf"
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(EXAMPLE / "_build" / "report.llf", output)
    print(output)


if __name__ == "__main__":
    main()
