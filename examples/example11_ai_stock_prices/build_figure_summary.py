"""The five-year summary table, a row per company, best performer first."""

from __future__ import annotations

from common import dataset_package, figure_package

from limelight import ColumnFormat, Figure, TableViewSpec
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    money = ",.2f"
    fig = Figure(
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
        datasets=[dataset_package("summary")],
    )
    print(fig.write_pfig(figure_package("summary"), overwrite=True))


if __name__ == "__main__":
    main()
