"""Figure: both pulse experiments' trajectories on one phase plot.

Each line plots one simulation's dataset package, so the figure refers to
both packages and copies neither.
"""

from __future__ import annotations

from common import figure_package
from figures import simulation

from limelight import mpl_subplots
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    pulse = simulation("pulse-input-constant-state")
    large_pulse = simulation("large-pulse-input-constant-state")
    fig, ax = mpl_subplots()
    ax.plot(pulse["prey"], pulse["predator"], label="Pulse +12")
    ax.plot(large_pulse["prey"], large_pulse["predator"], label="Pulse +24")
    ax.set_xlabel("Prey population")
    ax.set_ylabel("Predator population")
    ax.legend()
    fig.configure(
        id="input-phase-comparison",
        title="Pulse-size phase comparison",
        caption=(
            "Both one-time prey pulses create closed orbits; the larger pulse lands on "
            "a wider trajectory."
        ),
    )
    view = fig.view(id="input-phase-comparison-all")
    print(fig.write_pfig(figure_package("input-phase-comparison"), views=[view], overwrite=True))


if __name__ == "__main__":
    main()
