"""Figure: the deterministic populations over time, with the story's views of its seasons."""

from __future__ import annotations

from common import figure_package
from figures import populations_figure, simulation
from model import seasons

from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    run = simulation("population-simulation")
    s = seasons(run["time"], run["prey"], run["predator"])
    fig = populations_figure(
        "population-simulation",
        id="populations-over-time",
        title="Populations over time",
        caption="The predator population lags the prey population over each cycle.",
    )
    views = [
        fig.view(id="populations-season-1").xlim(0.0, s.season_4_window[0]),
        fig.view(id="populations-seasons-4-8")
        .xlim(s.season_4_window[0], s.season_8_window[1])
        .vspan(s.season_4_window[0], s.season_5_window[0], label="Season 4")
        .vspan(*s.season_5_window, label="Season 5"),
        fig.view(id="populations-phase-analysis")
        .xlim(*s.phase_analysis_window)
        .vspan(*s.season_5_window, label="Season 5")
        .annotate(start=s.prey_peak_point, label="Prey peak", color="seagreen", label_offset=(8.0, 10.0))
        .annotate(start=s.predator_peak_point, label="Predator peak", color="firebrick", label_offset=(8.0, -14.0)),
    ]
    print(fig.write_pfig(figure_package("populations-over-time"), views=views, overwrite=True))


if __name__ == "__main__":
    main()
