"""Generate the 50,000,000-point series: a 400 MB HDF5 file.

A step of its own, run only when this script changes (or the Python
packages, through uv.lock): the SConscript keeps the file from being
deleted before the step runs, and from `scons -c`, since it takes a while.
It is written beside its place and then moved there, and without
timestamps, so the same script writes the same bytes.
"""

from __future__ import annotations

import os
from pathlib import Path

import h5py
import numpy as np

from common import SERIES

POINT_COUNT = 50_000_000
BLOCK_SIZE = 1_000_000
DX = 0.001


def write_series(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    with h5py.File(partial, "w") as handle:
        dataset = handle.create_dataset("/y", shape=(POINT_COUNT,), dtype=np.float64, track_times=False)
        rng = np.random.default_rng(seed=30)
        for start in range(0, POINT_COUNT, BLOCK_SIZE):
            end = min(start + BLOCK_SIZE, POINT_COUNT)
            index = np.arange(start, end, dtype=np.float64)
            t = index * DX
            carrier = np.sin(t * 0.05) + 0.3 * np.sin(t * 0.9 + 1.7)
            drift = 0.0000005 * index
            noise = rng.normal(scale=0.15, size=end - start)
            dataset[start:end] = carrier + drift + noise
    os.replace(partial, path)


def main() -> None:
    os.chdir(Path(__file__).resolve().parent)
    write_series(Path(SERIES))
    print(SERIES)


if __name__ == "__main__":
    main()
