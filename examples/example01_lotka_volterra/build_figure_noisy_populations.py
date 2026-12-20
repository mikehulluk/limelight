"""Figure: the noisy, density-limited populations over time."""

from __future__ import annotations

from figures import populations_figure, simulation

from limelight.build import step


def main() -> None:
    out = step(__file__)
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
    fig.view("noisy-populations-all").xlim(0.0, end)
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
