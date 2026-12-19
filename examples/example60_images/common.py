"""What the build steps of this example share: where things are.

Every step runs from this folder (each calls `run_here(__file__)` first), so
the paths here are relative to it. `raw/photo.png` is the example's one
input: a small greyscale picture (made with numpy and Pillow, rings and a
dark patch on a gradient).
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

RAW_PHOTO = "raw/photo.png"
PHOTO_DATASET = "_build/data/photo.ssrec"
SIGNAL_FILE = "_build/data/signal.h5"
SIGNAL_DATASET = "_build/data/signal.ssrec"
PHOTO_PACKAGE = "_build/figures/photo.pfig"
SPECTROGRAM_PACKAGE = "_build/figures/spectrogram.pfig"
FIGURE_PACKAGES = [PHOTO_PACKAGE, SPECTROGRAM_PACKAGE]
REPORT = "_build/report.limelight"

# The signal: SAMPLE_RATE samples a second for SECONDS, from START.
START = "2026-03-01T09:00:00Z"
SAMPLE_RATE = 400
SECONDS = 30
