"""Write logs.sstemplate, the description of the rig's logs: run by hand, once.

The template says which files are the rig's logs (a glob, relative to the
template) and how to read each - its columns, units and time index - and
that a log only grows (`updates="append"`). The build scans it into the
dataset `_build/data/logs.ssrec` every time (`env.Scan`).
"""

from __future__ import annotations

import seriessource as ss

from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    template = ss.RecordingSpecTemplate(
        files=ss.Glob("raw/logs/run-*.csv"),
        updates="append",
        id="rig",
        title="Test rig logs",
        tables=[
            ss.TableTemplate(
                "force",
                index=ss.IrregularTime(column="time", unit="s", start="2026-12-18T09:00:00Z"),
                columns=[ss.Column("time", "double", unit="s"), ss.Column("force", "double", label="Force", unit="N")],
                part=ss.Part(arrays={"time": ss.CsvColumn(ss.FILE, "Time (s)"), "force": ss.CsvColumn(ss.FILE, "Force (N)")}),
            )
        ],
    )
    template.save("logs.sstemplate")
    print("logs.sstemplate")


if __name__ == "__main__":
    main()
