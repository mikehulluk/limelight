"""Assemble the walkthrough from its dataset packages, its figure packages and its story.

The figures arrive compiled, each from its own build step, with the views the
story shows. The numbers the story quotes are computed here from the
deterministic simulation's dataset package - the same data the figures plot.
The summary table is written here with the builders.
"""

from __future__ import annotations

from common import DATASETS, HERE, dataset_package, figure_package, report_output, run_here
from model import CONSTANT_PREDATOR, CONSTANT_PREY, LARGE_PREY_PULSE, PREY_PULSE, PULSE_TIME, seasons

from limelight import (
    AxisDataType,
    CellStyleRule,
    ColumnFormat,
    LimelightProject,
    PageGeometry,
    TableViewSpec,
    read_dataset_package,
)


def main() -> None:
    run_here()
    run = read_dataset_package(dataset_package("population-simulation"))
    s = seasons(run["time"], run["prey"], run["predator"])

    project = LimelightProject(
        title="Lotka-Volterra predator-prey walkthrough",
        subtitle="Small generated example",
        description=(
            "A simple generated Limelight package showing coupled predator-prey "
            "population cycles."
        ),
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=10.0),
        created="2026-08-05",
        document_version="0.1",
    )
    for dataset_id in DATASETS:
        project.add_dataset_package(dataset_package(dataset_id))

    project.add_figure_package(figure_package("populations-over-time"))
    project.add_figure_package(figure_package("phase-plot"))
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
    for figure_id in (
        "pulse-populations-over-time",
        "pulse-phase-plot",
        "large-pulse-populations-over-time",
        "input-phase-comparison",
        "noisy-populations-over-time",
        "noisy-phase-plot",
    ):
        project.add_figure_package(figure_package(figure_id))

    project.set_story_markdown(
        base_dir=HERE,
        markdown=f"""
# Simple Predator-Prey interactions with Lotka-Volterra

A compact walkthrough of predator-prey dynamics: first as a deterministic Lotka-Volterra cycle, then as a noisy population model with a stable coexistence attractor.

## The animals

The prey are rabbits and the predators are foxes. Neither is simulated as an
individual: the whole state of the model is two numbers, a prey population and
a predator population.

![A rabbit, standing in for the prey population](images/rabbit.png){{width="30%"}}

![A fox, standing in for the predator population](images/fox.png){{width="30%"}}

Those two illustrations are numbered in the same sequence as the plots, because
a reader working through the story has no reason to care which of them is a
photograph and which is a rendered figure.

## Overview

The backdrop is a coupled predator-prey system. Let $x(t)$ be the prey population and $y(t)$ be the predator population.

The deterministic Lotka-Volterra equations are:

$$
\\frac{{dx}}{{dt}} = \\alpha x - \\beta xy
$$

$$
\\frac{{dy}}{{dt}} = \\delta xy - \\gamma y
$$

The $\\alpha$ term grows prey, $\\beta$ removes prey through predation, $\\gamma$ removes predators through mortality, and $\\delta$ converts predation into predator growth.

## Season 1

In the first cycle, prey recover first. Predator growth follows after prey become abundant.

@figure(populations-season-1)

## Season 2 and onwards

From Season 2 onward, the same lagged pattern repeats. The five-cycle window shows the recurrence, with alternate Season bands labeled Season 1, Season 3, and Season 5.

@figure(populations-seasons-4-8)

If we plot the sizes of the populations, against each other, this gives us a phase-plot.

@figure(phase-cycle)

## Phase Plot

The phase plot removes time from the x-axis and shows the cycle as a trajectory through prey-predator state space. The closed loop in [Figure](#phase-cycle) is the same data as the time series above it, and the rabbits of [Figure](#rabbit) are its horizontal axis.

@figure(phase-plot-all)

## Phase Analysis

This view spans Seasons 4-8 of the deterministic time-series. Season 5 runs from one prey minimum to the next, lasting about {s.season_5_cycle_duration:.1f} time units. The dotted vertical markers show the minimum and maximum of each population within Season 5.

@figure(populations-phase-analysis)

Peak phase-lag: the predator peak follows the prey peak by {s.peak_lag:.2f} time units, or {s.peak_lag_angle:.0f} degrees of the Season 5 cycle. Trough phase-lag: the predator trough follows the prey trough by {s.trough_lag:.2f} time units, or {s.trough_lag_angle:.0f} degrees of the cycle.

Phase analysis treats each point as a full system state rather than a timestamp. The deterministic model returns to the same closed trajectory, so equal prey levels can imply different predator trends depending on where the state sits on the loop. The shaded box is bounded by the Season 5 extrema of each population: the loop touches every side of it and never leaves it.

@figure(phase-season-5-extrema)

## Small Additive Gaussian Noise

The noisy example adds a seeded Gaussian value with mean 0.0 to each population after every integration step. A weak carrying-capacity term makes the coexistence point a stable attractor, so the trajectory spirals inward and then fluctuates around that state.

@figure(noisy-populations-all)

@figure(noisy-phase-plot-all)

## Pulse Input from 'constant' state

For the deterministic Lotka-Volterra equations, fixed points satisfy:

$$
x(\\alpha - \\beta y) = 0
$$

$$
y(\\delta x - \\gamma) = 0
$$

So the fixed points are the collapsed state $(0, 0)$ and the coexistence state $(\\gamma / \\delta, \\alpha / \\beta) = ({CONSTANT_PREY:.2f}, {CONSTANT_PREDATOR:.2f})$.

The collapsed state remains collapsed only if both populations are exactly zero. It is not stable to a prey perturbation: if $y=0$, predators cannot appear, so a pulse into $x$ alone does not create predator-prey dynamics. The experiments below therefore start from the nonzero constant coexistence state. The pulse experiment injects {PREY_PULSE:.1f} prey once at the start of Season 2, $t={PULSE_TIME:.1f}$.

@figure(pulse-populations-pulse)

Before the pulse, both populations sit at the coexistence fixed point. The prey input moves the system away from that point; predators then rise in response, prey falls, and the deterministic system settles onto a closed orbit rather than damping back to the fixed point.

The second experiment uses another one-time prey pulse at the same time, but with size {LARGE_PREY_PULSE:.1f}, twice the first pulse. The larger displacement creates a wider closed orbit around the same coexistence fixed point.

@figure(large-pulse-populations-pulse)

The phase comparison makes the difference clearer: both inputs are one-time pulses, and the pulse size controls how far the state is displaced onto the surrounding orbit.

@figure(input-phase-comparison-all)

@figure(pulse-phase-plot-all)

## Summary statistics

The prey population time series above can be summarized with a few descriptive statistics, computed once at example-build time and shown here as a read-only table:

{project.story_figure("prey-summary-table")}
""",
    )
    print(project.write_archive(report_output(), overwrite=True))


if __name__ == "__main__":
    main()
