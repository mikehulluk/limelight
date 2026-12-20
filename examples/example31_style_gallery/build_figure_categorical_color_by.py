"""Figure: depth against temperature, each point coloured by its region as a category.

Written with the builders: a categorical colorBy has no matplotlib
equivalent to capture.
"""

from __future__ import annotations

from common import dataset_path

import figo

from limelight import Figure
from limelight.build import step


def main() -> None:
    out = step(__file__)
    fig = Figure.line(
        id="categorical-color-by",
        title="Categorical colorBy with markers",
        data="depth-measurements",
        x="depth-m",
        artists=[
            figo.Scatter(
                data="depth-measurements",
                y="temperature-c",
                label="Measurements",
                color_by="region",
                marker="^",
            )
        ],
        caption=(
            "Each point's color encodes its region as a category, with one legend entry per region "
            "and a non-default triangle marker."
        ),
        x_axis=figo.ContinuousAxis(label="Depth", unit="m"),
        y_axis=figo.ContinuousAxis(label="Temperature", unit="C"),
        datasets=[dataset_path("depth-measurements")],
    )
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
