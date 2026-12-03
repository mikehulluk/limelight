"""Build example90_performance_test's report without Snakemake.

The example itself is the folder `example90_performance_test/`: a Snakefile
with a rule for the data, one per figure and one for the report. This runs
the same steps, in order, and copies the report to `_build/examples/` like
every other example's.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "example90_performance_test"
FIGURE_COUNT = 30


def run(*step: str) -> None:
    subprocess.run([sys.executable, *step], cwd=EXAMPLE, check=True, stdout=subprocess.DEVNULL)


def main() -> None:
    run("build_data.py")
    # The figures are independent of each other, so they are drawn side by side.
    with ThreadPoolExecutor(max_workers=os.cpu_count()) as pool:
        list(pool.map(lambda number: run("build_figure.py", f"{number:02d}"), range(1, FIGURE_COUNT + 1)))
    run("build_report.py")
    output = ROOT / "_build" / "examples" / "example90-performance-test.llf"
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(EXAMPLE / "_build" / "report.llf", output)
    print(output)


if __name__ == "__main__":
    main()
