"""Figure: the force the rig logged, every run so far.

It plots the logs' dataset, the template's latest scan, so its figure package
refers to that dataset and holds no data; the x is the dataset's time index.
"""

from __future__ import annotations

from common import LOGS_PACKAGE

import figo

from limelight import Figure
from limelight.build import step


def main() -> None:
    out = step(__file__)
    fig = Figure.line(
        id="force",
        title="Force on the rig",
        data=LOGS_PACKAGE,
        x="",
        artists=[("force", "Force")],
        caption="Each run loads the spring and releases it; a run logged since the last build is drawn after the others.",
        y_axis=figo.ContinuousAxis(label="Force", unit="N"),
    )
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
