"""The five-year summary table, a row per company, best performer first."""

from __future__ import annotations

from common import dataset_path

import pfig

from limelight import Figure
from limelight.build import step


def main() -> None:
    out = step(__file__)
    money = ",.2f"
    fig = Figure(
        id="summary",
        title="Five-year summary",
        caption="Ordered by the change over the five years.",
        table=pfig.Table(
            data="summary",
            columns=["company", "ticker", "first", "last", "change", "high", "high-date"],
            header_style=["bold"],
            column_formats=[
                pfig.ColumnFormat(column="first", format=money),
                pfig.ColumnFormat(column="last", format=money),
                pfig.ColumnFormat(column="change", format="+,.0f"),
                pfig.ColumnFormat(column="high", format=money),
            ],
        ),
        datasets=[dataset_path("summary")],
    )
    print(fig.write_pfig(out))


if __name__ == "__main__":
    main()
