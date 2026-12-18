"""Figure: the day's readings as two linked traces, with a view of the morning.

It plots the readings' dataset, so its figure package refers to that
dataset (by id and its dataSha256) and holds no data at all; the report adds
the dataset, and the report's bundle copies the HDF5 file in, once.
"""

from __future__ import annotations

from common import READINGS_PACKAGE, TRACE_PACKAGE

from limelight import mpl_subplots, read_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    readings = read_dataset(READINGS_PACKAGE)
    fig, (top, bottom) = mpl_subplots(2, 1, sharex=True, figsize=(8, 5))
    top.series(readings, "temperature", color="#c0392b")
    top.set_ylabel("Temperature (°C)")
    bottom.series(readings, "pressure", color="#2c7fb8")
    bottom.set_ylabel("Pressure (kPa)")
    bottom.set_xlabel("Time (s)")
    fig.configure(id="trace", title="A day of readings")

    views = [
        fig.view(id="trace-day"),
        fig.view(id="trace-morning").xlim(6 * 3600, 12 * 3600),
    ]
    print(fig.write_pfig(TRACE_PACKAGE, views=views, overwrite=True))


if __name__ == "__main__":
    main()
