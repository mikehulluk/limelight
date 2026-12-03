"""The five-year summary table, a row per company, best performer first."""

from __future__ import annotations

from common import dataset_package, figure_package, run_here

from limelight import ColumnFormat, LimelightProject, TableViewSpec


def main() -> None:
    run_here()
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(dataset_package("summary"))
    money = ",.2f"
    project.add_figure(
        id="summary",
        title="Five-year summary",
        caption="Ordered by the change over the five years.",
        table_views=[
            TableViewSpec(
                id="summary-table",
                data="summary",
                columns=["company", "ticker", "first", "last", "change", "high", "high-date"],
                header_style=["Bold"],
                column_formats=[
                    ColumnFormat(column="first", format=money),
                    ColumnFormat(column="last", format=money),
                    ColumnFormat(column="change", format="+,.0f"),
                    ColumnFormat(column="high", format=money),
                ],
            )
        ],
    )
    print(project.write_figure_package("summary", figure_package("summary"), overwrite=True))


if __name__ == "__main__":
    main()
