"""Figure: the prey population's summary statistics, as a read-only table."""

from __future__ import annotations

from common import dataset_package, figure_package, run_here

from limelight import (
    AxisDataType,
    CellStyleRule,
    ColumnFormat,
    LimelightProject,
    TableViewSpec,
    figure_view_builder,
)


def main() -> None:
    run_here()
    # A table is written with the builders, in a project of the step's own.
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(dataset_package("prey-summary-stats"))
    project.add_line_figure(
        id="prey-summary-table",
        title="Prey population summary statistics",
        caption="Min/max/mean/sd of the prey population, computed at example-build time.",
        data="prey-summary-stats",
        x="statistic",
        y=[],
        x_axis=AxisDataType.continuous(label="Statistic"),
        y_axis=AxisDataType.continuous(label="Prey population"),
        table_views=[
            TableViewSpec(
                id="prey-summary-table-view",
                data="prey-summary-stats",
                column_formats=[ColumnFormat(column="prey", format=".2f")],
                header_style=["Bold"],
                cell_styles=[CellStyleRule(styles=["Italic"], column=0)],
            )
        ],
    )
    views = [figure_view_builder("prey-summary-table", id="prey-summary-table")]
    print(project.write_figure_package("prey-summary-table", figure_package("prey-summary-table"), views=views, overwrite=True))


if __name__ == "__main__":
    main()
