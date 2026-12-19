"""Parse the raw readings once, for every figure, and describe them once.

The figures read `_build/data/series.h5`, not the CSV: parsing is done here,
once, and only again when the CSV (or this script) changes. A real report's
raw data is usually much bigger and slower to parse than this.

The readings' one description - their columns, labels, units and time
index - is the dataset `_build/data/readings.ssrec`, a seriessource
recording that names the HDF5 file where it is, checked block by block,
rather than copying it. Each figure that plots the readings refers to that
dataset, and the report adds it once.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

import h5py
import numpy as np

from common import RAW, READINGS_PACKAGE, SERIES

import seriessource as ss

from limelight import hdf_array, hdf_dataset, write_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    with open(RAW, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    temperature = np.array([float(row["temperature_c"]) for row in rows])
    pressure = np.array([float(row["pressure_kpa"]) for row in rows])

    target = Path(SERIES)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the target and moved into place, so a failed run never
    # leaves a half-written file for the next step to trust.
    partial = target.with_name(target.name + ".part")
    with h5py.File(partial, "w") as handle:
        # No timestamps: the same readings give the same bytes, so the
        # dataset's checks of this file do not change needlessly.
        handle.create_dataset("/temperature_c", data=temperature, track_times=False)
        handle.create_dataset("/pressure_kpa", data=pressure, track_times=False)
    os.replace(partial, target)
    print(target)

    readings = hdf_dataset(
        id="readings",
        hdf5_path=SERIES,
        y_arrays=[
            hdf_array("temperature", "/temperature_c", label="Temperature", unit="°C"),
            hdf_array("pressure", "/pressure_kpa", label="Pressure", unit="kPa"),
        ],
        x=ss.Range(0, 60),
        x_column=ss.Column("time", "double", unit="s"),
    )
    print(write_dataset(readings, READINGS_PACKAGE, overwrite=True))


if __name__ == "__main__":
    main()
