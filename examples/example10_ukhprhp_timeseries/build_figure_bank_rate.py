"""The Bank Rate as steps, with a dot at each recorded change."""

from __future__ import annotations

from common import dataset_package, figure_package, run_here

from limelight import AxisDataType, LimelightProject, LineArtist, ScatterArtist


def main() -> None:
    run_here()
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(dataset_package("bank-rate-history-step"))
    project.add_dataset_package(dataset_package("bank-rate-history"))
    project.add_line_figure(
        id="bank-rate-history",
        title="Historic Bank of England interest rate",
        data="bank-rate-history-step",
        x="calendar-day",
        y=[LineArtist("rate", label="Bank Rate", id="bank-rate-step-line")],
        scatter=[
            ScatterArtist(
                "rate",
                id="bank-rate-change-points",
                data="bank-rate-history",
                size_by="dot-size",
            )
        ],
        caption=(
            "Bank of England Bank Rate changes from the source CSV. The line is expanded "
            "into steps and dots mark the recorded change dates."
        ),
        x_axis=AxisDataType.time_series(label="CalendarDay", calendar="CalendarDay", share_group="bank-rate-date"),
        y_axis=AxisDataType.continuous(label="Bank Rate", unit="%"),
    )
    print(project.write_figure_package("bank-rate-history", figure_package("bank-rate-history"), overwrite=True))


if __name__ == "__main__":
    main()
