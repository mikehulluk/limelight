"""Figure: the deterministic phase plot, with the story's views of the cycle and of Season 5's extrema."""

from __future__ import annotations

from common import figure_package
from figures import phase_figure, simulation
from model import seasons

from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    run = simulation("population-simulation")
    s = seasons(run["time"], run["prey"], run["predator"])
    fig = phase_figure(
        "population-simulation",
        id="phase-plot",
        title="Phase plot",
        caption="The phase plot shows the cyclic relationship between prey and predator populations.",
    )
    views = [
        fig.view(id="phase-cycle").xlim(0.0, max(run["prey"]) * 1.05).ylim(0.0, max(run["predator"]) * 1.05),
        fig.view(id="phase-plot-all"),
        fig.view(id="phase-season-5-extrema").shade(x=s.prey_range, y=s.predator_range, label="Season 5 extrema"),
    ]
    print(fig.write_pfig(figure_package("phase-plot"), views=views, overwrite=True))


if __name__ == "__main__":
    main()
