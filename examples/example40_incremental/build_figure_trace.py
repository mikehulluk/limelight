"""Figure: the day's readings as two linked traces, with a view of the morning.

It plots the readings' dataset package, so its figure package refers to
that package (by id and a digest of its data) and holds no data at all; the
report adds the dataset package, and `LL bundle` copies the HDF5 file in,
once, when the report has to leave this computer.
"""

from __future__ import annotations

from common import READINGS_PACKAGE, TRACE_PACKAGE

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    source = read_dataset_package(READINGS_PACKAGE).source
    fig, (top, bottom) = mpl_subplots(2, 1, sharex=True, figsize=(8, 5))
    top.series(source, "temperature", color="#c0392b")
    top.set_ylabel("Temperature (°C)")
    bottom.series(source, "pressure", color="#2c7fb8")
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
