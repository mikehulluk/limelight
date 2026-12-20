"""What the build steps of this example share: where things are.

Every step runs from this folder (each calls `step(__file__)` first), so
the paths here are relative to it. `raw/photo.png` is the example's one
input: a small greyscale picture (made with numpy and Pillow, rings and a
dark patch on a gradient).
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

RAW_PHOTO = "raw/photo.png"
PHOTO_DATASET = "_build/data/photo.ssrec"
SIGNAL_FILE = "_build/data/signal.h5"
SIGNAL_DATASET = "_build/data/signal.ssrec"
PHOTO_PACKAGE = "_build/figures/photo.figo"
SPECTROGRAM_PACKAGE = "_build/figures/spectrogram.figo"
FIGURE_PACKAGES = [PHOTO_PACKAGE, SPECTROGRAM_PACKAGE]

# The signal: SAMPLE_RATE samples a second for SECONDS, from START.
START = "2026-03-01T09:00:00Z"
SAMPLE_RATE = 400
SECONDS = 30
