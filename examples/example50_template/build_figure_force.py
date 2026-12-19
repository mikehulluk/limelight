"""Figure: the force the rig logged, every run so far.

It plots the logs' dataset, the template's latest scan, so its figure package
refers to that dataset and holds no data; the x is the dataset's time index.
"""

from __future__ import annotations

from common import FIGURE_PACKAGE, LOGS_PACKAGE

from limelight import AxisDataType, Figure
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    fig = Figure.line(
        id="force",
        title="Force on the rig",
        data=LOGS_PACKAGE,
        x="",
        artists=[("force", "Force")],
        caption="Each run loads the spring and releases it; a run logged since the last build is drawn after the others.",
        y_axis=AxisDataType.continuous(label="Force", unit="N"),
    )
    print(fig.write_pfig(FIGURE_PACKAGE, overwrite=True))


if __name__ == "__main__":
    main()
