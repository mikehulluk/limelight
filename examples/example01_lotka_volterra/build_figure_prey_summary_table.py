"""Figure: the prey population's summary statistics, as a read-only table."""

from __future__ import annotations

from common import dataset_package, figure_package

from limelight import CellStyleRule, ColumnFormat, Figure, TableViewSpec
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    fig = Figure(
        id="prey-summary-table",
        title="Prey population summary statistics",
        caption="Min/max/mean/sd of the prey population, computed at example-build time.",
        table_views=[
            TableViewSpec(
                id="prey-summary-table-view",
                data="prey-summary-stats",
                column_formats=[ColumnFormat(column="prey", format=".2f")],
                header_style=["Bold"],
                cell_styles=[CellStyleRule(styles=["Italic"], column=0)],
            )
        ],
        datasets=[dataset_package("prey-summary-stats")],
    )
    views = [fig.view(id="prey-summary-table")]
    print(fig.write_pfig(figure_package("prey-summary-table"), views=views, overwrite=True))


if __name__ == "__main__":
    main()
