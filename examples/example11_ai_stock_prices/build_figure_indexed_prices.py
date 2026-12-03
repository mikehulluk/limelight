"""Every company's closes divided by its first, on a log scale."""

from __future__ import annotations

from common import dataset_package, figure_package, run_here
from prices import CHIPS, DATE_AXIS, PLATFORMS

from limelight import AxisDataType, LimelightProject, LineArtist, Panel, read_dataset_package


def main() -> None:
    run_here()
    package = read_dataset_package(dataset_package("indexed-prices"))
    columns = package.dataset.arrays
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(package.path)
    project.add_figure(
        id="indexed-prices",
        title="Growth since the first day",
        caption="Each close divided by the company's first close, times 100, on a log scale.",
        panels=[
            Panel(
                lines=[LineArtist(ticker, label=columns[ticker].label) for ticker in CHIPS + PLATFORMS],
                data="indexed-prices",
                x="calendar-day",
                x_axis=DATE_AXIS,
                y_axis=AxisDataType.continuous(label="First day = 100", scale="Log"),
            )
        ],
    )
    print(project.write_figure_package("indexed-prices", figure_package("indexed-prices"), overwrite=True))


if __name__ == "__main__":
    main()
