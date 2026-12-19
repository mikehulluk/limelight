"""The 50,000,000-point series' dataset.

The dataset - an .ssrec, checked block by block - names the series' HDF5
file (generate_series.py) rather than copying it, so the figure refers to
it where it is, and only the report's bundle copies it.
"""

from __future__ import annotations

from common import SERIES, SERIES_PACKAGE

import seriessource as ss

from limelight import SourceProvenance, hdf_array, hdf_dataset, write_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    series = hdf_dataset(
        id="bigseries",
        hdf5_path=SERIES,
        y_arrays=[hdf_array("y", "/y")],
        x=ss.Range(0, "1/1000"),
        x_column=ss.Column("time", "double", unit="s"),
        provenance=SourceProvenance(
            origin="Synthetic 50M-point series generated locally for testing the largeseries LOD cache.",
            release_date="2026-08-05",
        ),
    )
    print(write_dataset(series, SERIES_PACKAGE, overwrite=True))


if __name__ == "__main__":
    main()
