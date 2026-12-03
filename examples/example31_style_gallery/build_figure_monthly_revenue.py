"""Figure: 2024's monthly revenue on a calendar-month axis, with Q2 and a Q3 target marked.

Written with the builders, in a project of the step's own: the x comes from
the dataset's regular calendar Index rather than a column, and the view's
limits and decorators are given as dates.
"""

from __future__ import annotations

from common import dataset_package, figure_package, run_here

from limelight import AxisDataType, LimelightProject, figure_view_builder

FIGURE_ID = "monthly-revenue-over-time"


def main() -> None:
    run_here()
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(dataset_package("monthly-revenue"))
    project.add_line_figure(
        id=FIGURE_ID,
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
    )
    view = (
        figure_view_builder(FIGURE_ID, id=FIGURE_ID)
        .xlim("2024-01-01", "2024-12-31")
        .vspan("2024-04-01", "2024-06-30", label="Q2")
        .shade(x=("2024-07-01", "2024-09-30"), y=(150.0, 170.0), label="Q3 target", color="#2a9d8f", alpha=0.25)
    )
    print(project.write_figure_package(FIGURE_ID, figure_package(FIGURE_ID), views=[view], overwrite=True))

if __name__ == "__main__":
    main()
