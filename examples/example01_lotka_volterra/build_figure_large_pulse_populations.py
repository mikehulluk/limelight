"""Figure: the populations after a prey pulse twice as large."""

from __future__ import annotations

from common import figure_package
from figures import populations_figure, simulation
from model import PULSE_TIME

from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    fig = populations_figure(
        "large-pulse-input-constant-state",
        id="large-pulse-populations-over-time",
        title="Large pulse input from constant state",
        caption=(
            "A larger one-time prey pulse at Season 2 moves the system onto a wider "
            "closed orbit around the coexistence fixed point."
        ),
    )
    end = float(simulation("large-pulse-input-constant-state")["time"][-1])
    view = fig.view(id="large-pulse-populations-pulse").xlim(0.0, end).vline(PULSE_TIME, label="Pulse")
    print(fig.write_pfig(figure_package("large-pulse-populations-over-time"), views=[view], overwrite=True))


if __name__ == "__main__":
    main()
