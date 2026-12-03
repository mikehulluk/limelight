"""Private rent and house price annual inflation, a month at a time."""

from __future__ import annotations

from common import dataset_package, figure_package, run_here

from limelight import AxisDataType, LimelightProject, LineArtist


def main() -> None:
    run_here()
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(dataset_package("uk-house-price-rent-inflation"))
    project.add_line_figure(
        id="inflation-timeseries",
        title="Private rent and house price annual inflation",
        data="uk-house-price-rent-inflation",
        x="month-ordinal",
        y=[
            LineArtist("pipr", label="PIPR"),
            LineArtist("uk-hpi", label="UK HPI"),
        ],
        caption=(
            "Monthly annual inflation rates from the ONS Figure 1 CSV. The final UK HPI "
            "observation is blank in the source and is stored as null."
        ),
        x_axis=AxisDataType.time_series(label="Month", calendar="monthOrdinal1970", share_group="calendar-month"),
        y_axis=AxisDataType.continuous(label="Annual inflation", unit="%"),
    )
    print(project.write_figure_package("inflation-timeseries", figure_package("inflation-timeseries"), overwrite=True))


if __name__ == "__main__":
    main()
