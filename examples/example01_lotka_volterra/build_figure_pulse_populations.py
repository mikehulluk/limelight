"""Figure: the populations after a prey pulse at the coexistence fixed point."""

from __future__ import annotations

from figures import populations_figure, simulation
from model import PULSE_TIME

from limelight.build import step


def main() -> None:
    out = step(__file__)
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
    fig.view("pulse-populations-pulse").xlim(0.0, end).vline(PULSE_TIME, label="Pulse")
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
