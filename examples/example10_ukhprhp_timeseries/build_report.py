"""Assemble the report from its dataset packages, its figure packages and its story.

The ranges the story quotes are read here from the raw CSVs, as the data step reads them.
"""

from __future__ import annotations

from common import DATASETS, HERE, dataset_package, figure_package, report_output, run_here
from sources import read_bank_rate_history, read_fig1_hp, read_rpi_index

from limelight import LimelightProject, PageGeometry


def main() -> None:
    run_here()
    rows = read_fig1_hp()
    bank_rate_rows = read_bank_rate_history()
    rpi_rows = read_rpi_index()
    first = rows[0]
    last = rows[-1]
    first_bank_rate = bank_rate_rows[0]
    last_bank_rate = bank_rate_rows[-1]
    rpi_yoy_rows = [row for row in rpi_rows if row.yoy_change is not None]
    if not rpi_yoy_rows:
        raise ValueError("No year-on-year RPI rows could be calculated")
    first_rpi = rpi_yoy_rows[0]
    last_rpi = rpi_yoy_rows[-1]
    project = LimelightProject(
        title="UK private rent, house prices, and interest rates",
        subtitle="Monthly rent and house price inflation with Bank Rate and RPI context",
        description=(
            "An example built from ONS private rent and house price data, plus Bank of England "
            "Bank Rate history and ONS RPI data. Bank Rate and RPI dates are normalized to "
            "CalendarDay coordinates during import."
        ),
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=10.0),
        document_version="0.1",
    )
    for dataset_id in DATASETS:
        project.add_dataset_package(dataset_package(dataset_id))
    for figure_id in ("inflation-timeseries", "bank-rate-history", "uk-rpi-yoy-change"):
        project.add_figure_package(figure_package(figure_id))

    project.set_story_markdown(
        f"""
# UK Private Rent and House Prices

## 2026 July

This example reads `fig1_hp.csv`, an ONS-style CSV with a prose preamble followed by a monthly table.

The table runs from **{first.month}** to **{last.month}**. This generator keeps the original month labels and adds a numeric month ordinal, looked up via an irregular index array, that the plot formats as calendar months.

{project.story_figure("inflation-timeseries")}

# Bank of England Interest Rate

This figure reads `data.csv` from the Bank of England interest-rate source folder.

The import normalizes each source date to `CalendarDay`. The table runs from **{first_bank_rate.date}** to **{last_bank_rate.date}**. The plotted line is expanded into horizontal steps, with dots marking each recorded Bank Rate change.

{project.story_figure("bank-rate-history")}

# UK RPI Index

This figure reads `series-110826.csv` from the RPI source folder.

The import normalizes each source period to `CalendarDay` and calculates year-on-year percentage change. Annual rows compare with the prior year; monthly rows compare with the same month one year earlier. The calculated range runs from **{first_rpi.date}** to **{last_rpi.date}**.

{project.story_figure("uk-rpi-yoy-change")}
""",
        base_dir=HERE,
    )
    print(project.write_archive(report_output(), overwrite=True))


if __name__ == "__main__":
    main()
