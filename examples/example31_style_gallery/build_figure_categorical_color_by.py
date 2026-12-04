"""Figure: depth against temperature, each point coloured by its region as a category.

Written with the builders: a categorical colorBy has no matplotlib
equivalent to capture.
"""

from __future__ import annotations

from common import dataset_package, figure_package

from limelight import AxisDataType, Figure, ScatterArtist
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    fig = Figure.line(
        id="categorical-color-by",
        title="Categorical colorBy with markers",
        data="depth-measurements",
        x="depth-m",
        scatter=[
            ScatterArtist(
                array="temperature-c",
                label="Measurements",
                color_by="region",
                marker="^",
            )
        ],
        caption=(
            "Each point's color encodes its region as a category, with one legend entry per region "
            "and a non-default triangle marker."
        ),
        x_axis=AxisDataType.continuous(label="Depth", unit="m"),
        y_axis=AxisDataType.continuous(label="Temperature", unit="C"),
        datasets=[dataset_package("depth-measurements")],
    )
    print(fig.write_pfig(figure_package("categorical-color-by"), overwrite=True))


if __name__ == "__main__":
    main()
