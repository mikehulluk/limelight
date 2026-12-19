"""Figure: a spectrogram of the signal, above the signal, on one time axis.

The spectrogram is worked out here with numpy - the power in each frequency
band, a window of samples at a time - and drawn with pcolormesh over the
windows' start and end times and the bands' edges. Capture stores those
edges with the image, so the interactive figure puts every cell where the
preview does; the times are moments, so the panel's x axis is a time axis,
which the signal's panel shares. The signal itself is the dataset's,
referred to, not copied.
"""

from __future__ import annotations

import numpy as np

from common import SAMPLE_RATE, SIGNAL_DATASET, SPECTROGRAM_PACKAGE, START

from limelight import mpl_subplots, read_dataset
from limelight.build import run_here

WINDOW = 256  # samples a window
HOP = 128  # samples from one window to the next


def spectrogram(values: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The power (dB) in each band of each window, with the windows' time
    edges (datetime64) and the bands' frequency edges (Hz)."""
    count = (len(values) - WINDOW) // HOP + 1
    windows = np.stack([values[i * HOP : i * HOP + WINDOW] for i in range(count)])
    spectrum = np.fft.rfft(windows * np.hanning(WINDOW), axis=1)
    power = 10.0 * np.log10(np.abs(spectrum) ** 2 + 1e-6)
    # A window is drawn from its start to the next window's start.
    start = np.datetime64(START.rstrip("Z"), "ns")
    step = np.timedelta64(1_000_000_000 * HOP // SAMPLE_RATE, "ns")
    times = start + np.arange(count + 1) * step
    band = SAMPLE_RATE / WINDOW
    frequencies = (np.arange(WINDOW // 2 + 2) - 0.5).clip(min=0.0) * band
    return times, frequencies, power.T


def main() -> None:
    run_here(__file__)
    signal = read_dataset(SIGNAL_DATASET)
    times, frequencies, power = spectrogram(np.asarray(signal["voltage"], dtype=float))

    fig, (top, bottom) = mpl_subplots(2, 1, sharex=True, figsize=(8.0, 5.5), height_ratios=[2, 1])
    mesh = top.pcolormesh(times, frequencies, power, cmap="magma", vmin=-20.0, vmax=40.0, name="spectrogram")
    fig.colorbar(mesh, ax=[top.mpl_axes, bottom.mpl_axes], label="Power (dB)")
    top.set_ylabel("Frequency (Hz)")
    bottom.series(signal, "voltage", color="#2c7fb8")
    bottom.set_ylabel("Voltage (V)")
    bottom.set_xlabel("Time (UTC)")
    fig.configure(
        id="spectrogram",
        title="A signal and its spectrogram",
        caption=(
            "Above, the power in each 1.6 Hz band, a 0.64 s window every 0.32 s; below, the signal. "
            "The tone sweeps up and back, and the burst at 120 Hz shows between 18 s and 21 s."
        ),
    )
    views = [
        fig.view(id="spectrogram"),
        fig.view(id="spectrogram-burst").xlim("2026-03-01T09:00:16Z", "2026-03-01T09:00:23Z"),
    ]
    print(fig.write_pfig(SPECTROGRAM_PACKAGE, views=views, overwrite=True))


if __name__ == "__main__":
    main()
