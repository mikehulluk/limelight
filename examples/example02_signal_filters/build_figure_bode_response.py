"""Figure: the Bode magnitude and phase of the filter the dropdown picks.

Its view marks the input's component frequencies down both panels, so a
component lines up across the magnitude and the phase.
"""

from __future__ import annotations

from common import dataset_package, figure_package
from signals import COMPONENT_FREQUENCIES_HZ, FILTER, FILTER_FORM, FILTERS

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    bode = read_dataset_package(dataset_package("filter-bode"))
    frequency = bode["frequency-hz"]
    # The magnitude panel carries the story, so it gets twice the height of
    # the phase panel beneath it.
    fig, (magnitude, phase) = mpl_subplots(
        2, 1, sharex=True, share_x="bode-frequency", height_ratios=[2.0, 1.0], figsize=(8, 6)
    )
    for ax, prefix, suffix in ((magnitude, "magnitude-db", "Magnitude"), (phase, "phase-deg", "Phase")):
        for config in FILTERS:
            ax.plot(
                frequency,
                bode[f"{prefix}-{config.id}"],
                label=f"{config.label} ({suffix})",
                visible_when=FILTER.when(config.id),
            )
        ax.set_xscale("log")
        ax.legend()
    magnitude.set_ylabel("Magnitude (dB)")
    phase.set_ylabel("Phase (deg)")
    phase.set_xlabel("Frequency (Hz)")
    fig.configure(
        id="bode-response",
        title="Bode magnitude and phase response",
        caption=(
            "Magnitude and phase response of the selected low-pass filter, plotted against a "
            "logarithmically-spaced frequency axis."
        ),
        forms=[FILTER_FORM],
    )
    view = fig.view(id="bode-response")
    for frequency_hz in COMPONENT_FREQUENCIES_HZ:
        for panel in (1, 2):
            view.vline(frequency_hz, label=f"{frequency_hz:g} Hz", panel=panel)
    print(fig.write_pfig(figure_package("bode-response"), views=[view], overwrite=True))


if __name__ == "__main__":
    main()
