"""Figure: the populations after a prey pulse at the coexistence fixed point."""

from __future__ import annotations

from common import figure_package
from figures import populations_figure, simulation
from model import PULSE_TIME

from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    fig = populations_figure(
        "pulse-input-constant-state",
        id="pulse-populations-over-time",
        title="Pulse input from constant state",
        caption=(
            "The system starts at the coexistence fixed point. A prey pulse at Season 2 "
            "moves it onto a closed deterministic orbit."
        ),
    )
    end = float(simulation("pulse-input-constant-state")["time"][-1])
    view = fig.view(id="pulse-populations-pulse").xlim(0.0, end).vline(PULSE_TIME, label="Pulse")
    print(fig.write_pfig(figure_package("pulse-populations-over-time"), views=[view], overwrite=True))


if __name__ == "__main__":
    main()
