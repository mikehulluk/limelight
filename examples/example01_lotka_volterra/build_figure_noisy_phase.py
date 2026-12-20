"""Figure: the noisy trajectory spiralling in, over the deterministic one."""

from __future__ import annotations

from figures import simulation

from limelight import mpl_subplots
from limelight.build import step


def main() -> None:
    out = step(__file__)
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
    fig.view("noisy-phase-plot-all")
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
