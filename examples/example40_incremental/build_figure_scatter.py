"""Figure: pressure against temperature.

It plots the readings' dataset, read as every step reads a dataset
(`read_dataset`), so it depends on the dataset's .ssrec alone.
"""

from __future__ import annotations

from common import READINGS_PACKAGE, SCATTER_PACKAGE

from limelight import mpl_subplots, read_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    readings = read_dataset(READINGS_PACKAGE)

    fig, ax = mpl_subplots(figsize=(5, 4))
    ax.scatter(readings["temperature"], readings["pressure"], s=6, alpha=0.5, color="#2c7fb8")
    ax.set_xlabel("Temperature (°C)")
    ax.set_ylabel("Pressure (kPa)")
    fig.configure(id="scatter", title="Pressure against temperature")
    print(fig.write_pfig(SCATTER_PACKAGE, views=[fig.view(id="scatter-all")], overwrite=True))


if __name__ == "__main__":
    main()
