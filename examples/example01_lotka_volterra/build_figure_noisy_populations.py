"""Figure: the noisy, density-limited populations over time."""

from __future__ import annotations

from common import figure_package
from figures import populations_figure, simulation

from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    fig = populations_figure(
        "noisy-population-simulation",
        id="noisy-populations-over-time",
        title="Noisy populations over time",
        caption=(
            "Small additive Gaussian noise perturbs both populations while density-limited dynamics "
            "pull the system back toward stable coexistence."
        ),
    )
    end = float(simulation("noisy-population-simulation")["time"][-1])
    view = fig.view(id="noisy-populations-all").xlim(0.0, end)
    print(fig.write_pfig(figure_package("noisy-populations-over-time"), views=[view], overwrite=True))


if __name__ == "__main__":
    main()
