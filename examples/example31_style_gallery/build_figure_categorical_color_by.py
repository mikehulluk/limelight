"""Figure: depth against temperature, each point coloured by its region as a category.

Written with the builders, in a project of the step's own: a categorical
colorBy has no matplotlib equivalent to capture.
"""

from __future__ import annotations

from common import dataset_package, figure_package, run_here

from limelight import AxisDataType, LimelightProject, ScatterArtist, figure_view_builder


def main() -> None:
    run_here()
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(dataset_package("depth-measurements"))
    project.add_line_figure(
        id="categorical-color-by",
        title="Categorical colorBy with markers",
        data="depth-measurements",
        x="depth-m",
        y=[],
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
    )
    views = [figure_view_builder("categorical-color-by", id="categorical-color-by")]
    print(project.write_figure_package("categorical-color-by", figure_package("categorical-color-by"), views=views, overwrite=True))


if __name__ == "__main__":
    main()
