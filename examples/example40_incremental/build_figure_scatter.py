"""Figure: pressure against temperature.

A small figure whose points are its own: its two columns are captured into
the package itself, as CSV, so it is a plain `.pfig` that needs nothing
else. (The readings' dataset package is HDF5, which a figure refers to only
as a large series, so the scatter reads the file directly.)
"""

from __future__ import annotations

import h5py

from common import SCATTER_PACKAGE, SERIES

from limelight import mpl_subplots
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    with h5py.File(SERIES, "r") as handle:
        temperature = handle["/temperature_c"][:]
        pressure = handle["/pressure_kpa"][:]

    fig, ax = mpl_subplots(figsize=(5, 4))
    ax.scatter(temperature, pressure, s=6, alpha=0.5, color="#2c7fb8")
    ax.set_xlabel("Temperature (°C)")
    ax.set_ylabel("Pressure (kPa)")
    fig.configure(id="scatter", title="Pressure against temperature")
    print(fig.write_pfig(SCATTER_PACKAGE, views=[fig.view(id="scatter-all")], overwrite=True))


if __name__ == "__main__":
    main()
