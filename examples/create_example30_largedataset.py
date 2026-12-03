"""Build example30_largedataset's report without Snakemake, then bundle it.

The example itself is the folder `example30_largedataset/`: a Snakefile with
a rule for the data, one for the figure and one for the report. This runs
the same steps, in order, and bundles the report to `_build/examples/` like
every other example's. The 400 MB series is generated on the first run only.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "example30_largedataset"
sys.path.insert(0, str(ROOT / "src"))

from limelight.bundle import bundle  # noqa: E402

STEPS = ["build_data.py", "build_figure_largedataset.py", "build_report.py"]


def main() -> None:
    for step in STEPS:
        subprocess.run([sys.executable, step], cwd=EXAMPLE, check=True, stdout=subprocess.DEVNULL)
    output = ROOT / "_build" / "examples" / "example30-largedataset.llf"
    print(bundle(EXAMPLE / "_build" / "report.llf.local", output, overwrite=True))


if __name__ == "__main__":
    main()
