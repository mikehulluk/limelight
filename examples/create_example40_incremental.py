"""Build example40_incremental's report without Snakemake, then bundle it.

The example itself is the folder `example40_incremental/`: a Snakefile with
a rule per figure. This runs the same steps, in order, so the example is
built (and tested) where Snakemake is not installed; the bundled report is
written to `_build/examples/` like every other example's.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "example40_incremental"
sys.path.insert(0, str(ROOT / "src"))

from limelight.bundle import bundle  # noqa: E402

STEPS = ["build_data.py", "build_figure_trace.py", "build_figure_scatter.py", "build_report.py"]


def main() -> None:
    for step in STEPS:
        subprocess.run([sys.executable, step], cwd=EXAMPLE, check=True, stdout=subprocess.DEVNULL)
    output = ROOT / "_build" / "examples" / "example40-incremental.llf"
    print(bundle(EXAMPLE / "_build" / "report.llf.local", output, overwrite=True))


if __name__ == "__main__":
    main()
