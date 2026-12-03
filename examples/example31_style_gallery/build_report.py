"""Assemble the gallery from its dataset packages, its figure packages and its story.

The four captured figures arrive compiled, each from its own build step. The
two written with the builders - a categorical colorBy and a calendar-month
axis, which matplotlib has no equivalent of - are declared here, against the
same dataset packages the captured figures plot.
"""

from __future__ import annotations

from pathlib import Path

from common import DATASETS, dataset_package, figure_package, report_output, run_here

from limelight import (
    AxisDataType,
    LimelightProject,
    PageGeometry,
    ScatterArtist,
    axes_action_add_rect_decorator,
    axes_action_add_utc_time_window_decorator,
    axes_action_set_x_utc_time_limits,
    figure_view_action,
)

REGIONS = ["North", "South", "East", "West"]


def main() -> None:
    run_here()
    project = LimelightProject(
        title="Plot styling gallery",
        subtitle="Explicit colors, markers, linestyles, colorBy, and size legends",
        description=(
            "A small synthetic gallery demonstrating explicit artist styling: named/hex colors, "
            "line styles, markers, a continuous colorBy with a colorbar and size legend, and a "
            "categorical colorBy with per-category legend entries."
        ),
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=5.0),
        document_version="0.1",
    )
    for dataset_id in DATASETS:
        project.add_dataset_package(dataset_package(dataset_id))
    project.add_discrete_control_parameter(
        id="highlight-region",
        label="Highlighted region",
        options=[(region, region) for region in REGIONS],
        default=REGIONS[0],
    )
    # In the gallery's order: the captured figures arrive compiled, between
    # the two written here.
    project.add_figure_package(figure_package("explicit-styling"))
    project.add_figure_package(figure_package("continuous-color-by"))
    project.add_line_figure(
        id="categorical-color-by",
        title="Categorical colorBy with markers",
        data="depth-measurements",
        x="depth-m",
        y=[],
        scatter=[
            ScatterArtist(
                array="temperature-c",
                label="Measurements",
                color_by="region",
                marker="^",
            )
        ],
        caption=(
            "Each point's color encodes its region as a category, with one legend entry per region "
            "and a non-default triangle marker."
        ),
        x_axis=AxisDataType.continuous(label="Depth", unit="m"),
        y_axis=AxisDataType.continuous(label="Temperature", unit="C"),
    )

    project.add_figure_package(figure_package("discrete-region-axis"))
    project.add_figure_package(figure_package("discrete-event-axis"))

    project.add_line_figure(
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
    )
    revenue_actions = [
        figure_view_action(
            "monthly-revenue-over-time",
            axes_action_set_x_utc_time_limits("2024-01-01", "2024-12-31"),
        ),
        figure_view_action(
            "monthly-revenue-over-time",
            axes_action_add_utc_time_window_decorator(start="2024-04-01", end="2024-06-30", label="Q2"),
        ),
        figure_view_action(
            "monthly-revenue-over-time",
            axes_action_add_rect_decorator(
                x_lower="2024-07-01",
                x_upper="2024-09-30",
                y_lower=150.0,
                y_upper=170.0,
                label="Q3 target",
                color="#2a9d8f",
                alpha=0.25,
            ),
        ),
    ]

    project.set_story_markdown(
        f"""
# Plot Styling Gallery

This example demonstrates the explicit styling controls available on plot artists: `color`,
`marker`, `linestyle`, `colorBy`, and the size legend for `sizeBy`.

## Explicit color and linestyle

Line artists can set an explicit `color` (a named matplotlib color or a hex string) and
`linestyle` (`"-"`, `"--"`, `"-."`, or `":"`). A line with neither falls back to the default
color cycle and a solid line.

{project.story_figure("explicit-styling")}

## Continuous colorBy

Scatter artists can set `colorBy` to a numeric column. Limelight detects the column is numeric and
maps it through a colormap, adding a colorbar. Combined with `sizeBy`, a size legend is also
shown.

{project.story_figure("continuous-color-by")}

## Categorical colorBy

When `colorBy` names a text/category column instead, Limelight draws one differently-colored group
per distinct value, each with its own legend entry. The `marker` field selects a non-default
marker shape.

{project.story_figure("categorical-color-by")}

## Discrete x-axis

A discrete x-axis places one point per named category (in first-appearance order) instead of a
numeric coordinate. The first figure above also shows a titled control panel above its plot.

{project.story_figure("discrete-region-axis")}

## Discrete y-axis

A discrete y-axis gives each category a row. Its categories can be declared, which fixes the order
of the rows and refuses any other value; otherwise they follow first appearance across the panel's
artists. With `linestyle="none"`, a line artist draws its markers alone, as a raster of events.

{project.story_figure("discrete-event-axis")}

## Calendar month axis with UTC-time limits

A dataset can use a regular calendar Index (`Index.regular_calendar(unit="month", ...)`) instead
of an explicit x column, converting month-since-epoch offsets into real calendar dates. Combined
with a `timeSeries` axis declaring `calendar="CalendarDay"`, the ticks land on real month
boundaries, and `axes_action_set_x_utc_time_limits`/`axes_action_add_utc_time_window_decorator`
set limits and decorators with plain ISO date strings instead of numeric coordinates. The
`axes_action_add_rect_decorator` box takes its x bounds as dates on this axis and its y bounds
as revenue, and shades the region without changing what the axes show.

{project.story_figure("monthly-revenue-over-time", actions=revenue_actions)}
""",
        base_dir=Path(".").resolve(),
    )
    print(project.write_archive(report_output(), overwrite=True))


if __name__ == "__main__":
    main()
