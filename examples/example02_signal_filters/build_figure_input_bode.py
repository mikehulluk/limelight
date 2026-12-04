"""Figure: the unfiltered input's spectrum, magnitude above phase, with a view marking the three components."""

from __future__ import annotations

from common import dataset_package, figure_package
from signals import COMPONENT_FREQUENCIES_HZ

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    spectrum = read_dataset_package(dataset_package("input-signal-bode"))
    frequency = spectrum["frequency-hz"]
    fig, (magnitude, phase) = mpl_subplots(2, 1, sharex=True)
    magnitude.stem(frequency, spectrum["magnitude-db"], bottom=-245.0, basefmt=" ", label="Magnitude")
    magnitude.set_ylabel("Magnitude (dB)")
    phase.plot(frequency, spectrum["phase-deg"], label="Phase")
    phase.set_ylabel("Phase (deg)")
    for axes in (magnitude, phase):
        axes.set_xscale("log")
        axes.set_xlabel("Frequency (Hz)")
        axes.legend()
    fig.configure(
        id="input-bode",
        title="Original signal Bode plot",
        caption=(
            "Full FFT magnitude and phase spectrum of the unfiltered input, plotted over every frequency "
            "bin rather than just the three component peaks. The 2, 13, and 45 Hz components each complete "
            "a whole number of cycles in the 3 second analysis window, so there is essentially no spectral "
            "leakage: magnitude between peaks sits at the numerical noise floor, and phase there is "
            "meaningless noise rather than filter phase delay."
        ),
    )
    # The same marker down both panels, so a component lines up across them.
    markers = fig.view(id="input-bode-markers")
    for frequency_hz in COMPONENT_FREQUENCIES_HZ:
        for panel in (1, 2):
            markers.vline(frequency_hz, label=f"{frequency_hz:g} Hz", panel=panel)
    print(fig.write_pfig(figure_package("input-bode"), views=[markers], overwrite=True))


if __name__ == "__main__":
    main()
