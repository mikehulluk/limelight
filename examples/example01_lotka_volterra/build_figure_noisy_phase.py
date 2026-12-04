"""Figure: the noisy trajectory spiralling in, over the deterministic one."""

from __future__ import annotations

from common import figure_package
from figures import simulation

from limelight import mpl_subplots
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    noisy = simulation("noisy-population-simulation")
    deterministic = simulation("population-simulation")
    fig, ax = mpl_subplots()
    ax.plot(noisy["prey"], noisy["predator"], label="Noisy trajectory")
    ax.plot(deterministic["prey"], deterministic["predator"], label="Deterministic trajectory", alpha=0.3)
    ax.set_xlabel("Prey population")
    ax.set_ylabel("Predator population")
    ax.legend()
    fig.configure(
        id="noisy-phase-plot",
        title="Noisy phase plot",
        caption=(
            "The noisy trajectory spirals toward the coexistence attractor and then wanders "
            "around it under continuing population shocks."
        ),
    )
    view = fig.view(id="noisy-phase-plot-all")
    print(fig.write_pfig(figure_package("noisy-phase-plot"), views=[view], overwrite=True))


if __name__ == "__main__":
    main()
