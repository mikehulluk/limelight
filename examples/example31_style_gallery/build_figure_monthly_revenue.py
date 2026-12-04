"""Figure: 2024's monthly revenue on a calendar-month axis, with Q2 and a Q3 target marked.

Written with the builders: the x comes from the dataset's regular calendar
Index rather than a column, and the view's limits and decorators are given
as dates.
"""

from __future__ import annotations

from common import dataset_package, figure_package

from limelight import AxisDataType, Figure
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    fig = Figure.line(
        id="monthly-revenue-over-time",
        title="Monthly revenue",
        data="monthly-revenue",
        x="",
        y=[("revenue", "Revenue")],
        caption=(
            "The x-axis comes from the dataset's regular calendar Index (one row per month of "
            "2024), not from an explicit x column."
        ),
        x_axis=AxisDataType.time_series(label="Month", calendar="CalendarDay"),
        y_axis=AxisDataType.continuous(label="Revenue", unit="USD"),
        datasets=[dataset_package("monthly-revenue")],
    )
    view = (
        fig.view(id=fig.id)
        .xlim("2024-01-01", "2024-12-31")
        .vspan("2024-04-01", "2024-06-30", label="Q2")
        .shade(x=("2024-07-01", "2024-09-30"), y=(150.0, 170.0), label="Q3 target", color="#2a9d8f", alpha=0.25)
    )
    print(fig.write_pfig(figure_package(fig.id), views=[view], overwrite=True))


if __name__ == "__main__":
    main()
