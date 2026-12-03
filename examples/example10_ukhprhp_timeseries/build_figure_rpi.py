"""The RPI's year-on-year change, annual and monthly."""

from __future__ import annotations

from common import dataset_package, figure_package, run_here

from limelight import AxisDataType, LimelightProject, LineArtist


def main() -> None:
    run_here()
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(dataset_package("uk-rpi-index"))
    project.add_line_figure(
        id="uk-rpi-yoy-change",
        title="UK RPI year-on-year change",
        data="uk-rpi-index",
        x="calendar-day",
        y=[
            LineArtist("annual-yoy-change", label="Annual RPI YoY", id="annual-rpi-yoy-line"),
            LineArtist("monthly-yoy-change", label="Monthly RPI YoY", id="monthly-rpi-yoy-line"),
        ],
        caption=(
            "Year-on-year percentage change calculated from the RPI index source. "
            "Annual values compare with the prior year; monthly values compare with the same month one year earlier."
        ),
        x_axis=AxisDataType.time_series(label="CalendarDay", calendar="CalendarDay", share_group="rpi-calendar-day"),
        y_axis=AxisDataType.continuous(label="Year-on-year change", unit="%"),
    )
    print(project.write_figure_package("uk-rpi-yoy-change", figure_package("uk-rpi-yoy-change"), overwrite=True))


if __name__ == "__main__":
    main()
