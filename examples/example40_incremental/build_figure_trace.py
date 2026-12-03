"""Figure: the day's readings as two linked traces, with a view of the morning.

Its data stays in `_build/data/series.h5`: the package is a `.pfigf.local`,
which names that file (by a path relative to itself, with its SHA-256)
rather than copying it in. `LL bundle` copies it in, once, when the report
has to leave this computer.
"""

from __future__ import annotations

from common import TRACE_PACKAGE, readings_source, run_here

from limelight import mpl_subplots


def main() -> None:
    run_here()
    source = readings_source()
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
