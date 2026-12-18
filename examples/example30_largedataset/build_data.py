"""Generate the 50,000,000-point series, and its dataset.

The series is a 400 MB HDF5 file, so it is generated only when it is not
there (the SConscript marks it precious, so SCons never deletes it before
this step runs, nor with `scons -c`). The dataset - an .ssrec, checked
block by block - names the file rather than copying it, so the figure
refers to it where it is, and only the report's bundle copies it.
"""

from __future__ import annotations

import os
from pathlib import Path

import h5py
import numpy as np

from common import SERIES, SERIES_PACKAGE

from limelight import Index, SourceProvenance, hdf_array, hdf_dataset, write_dataset
from limelight.build import run_here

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
    run_here(__file__)
    series = Path(SERIES)
    if not series.exists():
        print(f"Generating {POINT_COUNT:,}-point HDF5 source at {series} ...")
        write_series(series)
    source = hdf_dataset(
        id="bigseries",
        hdf5_path=SERIES,
        y_arrays=[hdf_array("y", "/y")],
        index=Index.regular_time("1/1000 s"),
        provenance=SourceProvenance(
            origin="Synthetic 50M-point series generated locally for testing the largeseries LOD cache.",
            release_date="2026-08-05",
        ),
    )
    print(write_dataset(source, SERIES_PACKAGE, overwrite=True))


if __name__ == "__main__":
    main()
