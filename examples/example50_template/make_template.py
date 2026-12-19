"""Write logs.sstemplate, the description of the rig's logs: run by hand, once.

The template says which files are the rig's logs (a glob, relative to the
template) and how to read each - its columns, units and time index - and
that a log only grows (`updates="append"`). The build scans it into the
dataset `_build/data/logs.ssrec` every time (`env.Scan`).
"""

from __future__ import annotations

import os
from pathlib import Path

import seriessource as ss


def main() -> None:
    # Not a build step: run by hand, from anywhere, it writes beside itself.
    os.chdir(Path(__file__).resolve().parent)
    template = ss.RecordingSpecTemplate(
        files=ss.Glob("raw/logs/run-*.csv"),
        updates="append",
        id="rig",
        title="Test rig logs",
        tables=[
            ss.TableTemplate(
                "force",
                x="time",
                columns=[ss.Column("time", "datetime"), ss.Column("force", "double", label="Force", unit="N")],
                part=ss.Part(arrays={"time": ss.Csv(ss.FILE, "Time (s)", unit="s", origin="2026-12-18T09:00:00Z"),
                                     "force": ss.Csv(ss.FILE, "Force (N)")}),
            )
        ],
    )
    template.save("logs.sstemplate", overwrite=True)
    print("logs.sstemplate")


if __name__ == "__main__":
    main()
