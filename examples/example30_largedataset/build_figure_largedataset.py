"""Figure: the whole series, as a min/max envelope.

`ax.series` draws the dataset package's source as lightspeed's min/max
envelope - here, as a preview, and in the app - and the figure package
refers to the dataset package rather than holding any of its 400 MB.
The index is relative (elapsed seconds), so this is a number line, not a
calendar axis.
"""

from __future__ import annotations

from common import FIGURE_PACKAGE, SERIES_PACKAGE

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here

POINT_COUNT = 50_000_000


def main() -> None:
    run_here(__file__)
    series = read_dataset_package(SERIES_PACKAGE)
    fig, ax = mpl_subplots()
    ax.series(series.source, "y")
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Value")
    fig.configure(
        id="largedataset-figure",
        title="50M-point synthetic series",
        caption=(
            f"A {POINT_COUNT:,}-point synthetic series backed by an HDF5 file. "
            "Rendered as a min/max envelope; pan and zoom to see it re-level."
        ),
    )
    print(fig.write_pfig(FIGURE_PACKAGE, views=[fig.view(id="largedataset-figure-view0")], overwrite=True))


if __name__ == "__main__":
    main()
