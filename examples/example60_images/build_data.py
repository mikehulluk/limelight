"""The two datasets: the photograph, as it is, and a recorded signal.

The photograph's dataset names `raw/photo.png` where it is, as an image of
one channel (`ss.Array2D.image`, read with Pillow), checked block by block:
nothing is copied. The signal is written with seriessource's writer: a tone
that sweeps up from 20 Hz to 160 Hz and back, with a burst at 120 Hz, over
noise, sampled 400 times a second.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from common import (
    PHOTO_DATASET,
    RAW_PHOTO,
    SAMPLE_RATE,
    SECONDS,
    SIGNAL_DATASET,
    SIGNAL_FILE,
    START,
)

import seriessource as ss

from limelight import write_dataset
from limelight.build import run_here


def photo() -> None:
    spec = ss.RecordingSpec(
        id="photo",
        title="A photograph",
        images=[ss.Image("photo", ss.Array2D.image(RAW_PHOTO), dtype="natural", label="Brightness")],
    )
    print(write_dataset(spec.checked(), PHOTO_DATASET, overwrite=True))


def signal() -> None:
    t = np.arange(SAMPLE_RATE * SECONDS) / SAMPLE_RATE
    # The tone's frequency rises and falls once; its phase is the frequency's integral.
    frequency = 20.0 + 140.0 * np.sin(np.pi * t / SECONDS) ** 2
    phase = 2 * np.pi * np.cumsum(frequency) / SAMPLE_RATE
    burst = np.where((t > 18.0) & (t < 21.0), 0.6 * np.sin(2 * np.pi * 120.0 * t), 0.0)
    noise = np.random.default_rng(60).normal(0.0, 0.3, t.size)
    values = np.sin(phase) + burst + noise

    target = Path(SIGNAL_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)  # the last build's: the writer writes a file anew
    with ss.RecordingWriter(target, id="signal") as out:
        out.table(
            "signal",
            columns=[ss.Column("voltage", "double", label="Voltage", unit="V")],
            x=ss.Range(START, f"{1_000_000_000 // SAMPLE_RATE} ns"),
            x_name="time",
        )
        out.write("signal", {"voltage": values})
    print(write_dataset(out.spec, SIGNAL_DATASET, overwrite=True))


def main() -> None:
    run_here(__file__)
    photo()
    signal()


if __name__ == "__main__":
    main()
