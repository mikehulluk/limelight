"""Figure: the phase plot of the pulse experiment."""

from __future__ import annotations

from figures import phase_figure

from limelight.build import step


def main() -> None:
    out = step(__file__)
    fig = phase_figure(
        "pulse-input-constant-state",
        id="pulse-phase-plot",
        title="Pulse phase plot",
        caption=(
            "A one-time prey injection from the fixed point creates a closed orbit around "
            "the coexistence state."
        ),
    )
    fig.view("pulse-phase-plot-all")
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
