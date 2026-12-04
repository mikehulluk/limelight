"""Figure: the phase plot of the pulse experiment."""

from __future__ import annotations

from common import figure_package
from figures import phase_figure

from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    fig = phase_figure(
        "pulse-input-constant-state",
        id="pulse-phase-plot",
        title="Pulse phase plot",
        caption=(
            "A one-time prey injection from the fixed point creates a closed orbit around "
            "the coexistence state."
        ),
    )
    print(fig.write_pfig(figure_package("pulse-phase-plot"), views=[fig.view(id="pulse-phase-plot-all")], overwrite=True))


if __name__ == "__main__":
    main()
