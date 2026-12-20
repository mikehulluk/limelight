"""Figure: the prey population's summary statistics, as a read-only table."""

from __future__ import annotations

from common import dataset_path

import figo

from limelight import Figure
from limelight.build import step


def main() -> None:
    out = step(__file__)
    fig = Figure(
        id="prey-summary-table",
        title="Prey population summary statistics",
        caption="Min/max/mean/sd of the prey population, computed at example-build time.",
        table=figo.Table(
            data="prey-summary-stats",
            column_formats=[figo.ColumnFormat(column="prey", format=".2f")],
            header_style=["bold"],
            cell_styles=[figo.CellStyle(styles=["italic"], column=0)],
        ),
        datasets=[dataset_path("prey-summary-stats")],
    )
    fig.view("prey-summary-table")
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
