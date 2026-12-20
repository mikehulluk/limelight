"""The smallest report: a week of battery readings, one figure and a story,
written in one step with limelight's API.

The data is two datasets made in memory (`csv_dataset`), the figure is built
in Python (`Figure` and `Panel`, pfig's model) with one view and a dropdown,
and the project gathers them with the story and writes the bundle. The
build proofs it with `LL pdf`. A report whose figures and data take longer
to make builds them a step at a time: see example40.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pfig

from limelight import (
    ControlParameter,
    Figure,
    LimelightProject,
    PageGeometry,
    Panel,
    SourceProvenance,
    column,
    csv_dataset,
)
from limelight.build import step

DAYS = np.array(["2026-08-01", "2026-08-01", "2026-08-02", "2026-08-02", "2026-08-03", "2026-08-03", "2026-08-04"],
                dtype="datetime64[D]")

# The readings as logged, a few a day.
RAW = csv_dataset(
    id="raw-measurements",
    title="Raw measurements",
    columns={
        "day": column(DAYS, dtype="date", label="Day", description="Collection day"),
        "voltage": column([4.18, 4.16, 4.10, 4.08, 4.01, 3.98, 3.92], label="Voltage", unit="V",
                          description="Measured battery voltage"),
        "temperature": column([21.4, 21.7, 22.0, 22.2, 22.5, 22.8, 23.1], label="Temperature", unit="C",
                              description="Ambient temperature near the logger"),
    },
    provenance=SourceProvenance(origin="Synthetic sensor readings generated for this example.",
                                release_date="2026-08-05"),
)

# One row a day from 2026-08-01: the days are what the figure's calendar axis draws against.
DAILY = csv_dataset(
    id="daily-summary",
    title="Daily summary",
    x="day",
    columns={
        "day": column(np.unique(DAYS), dtype="date", label="Day", description="Collection day"),
        "mean-voltage": column([4.17, 4.09, 3.995, 3.92], label="Mean voltage", unit="V",
                               description="Daily mean voltage"),
        "mean-temperature": column([21.55, 22.10, 22.65, 23.10], label="Mean temperature", unit="C",
                                   description="Daily mean temperature"),
    },
)

# A parameter the figure's form sets: declared once, and the figure carries it.
SENSOR_SITE = ControlParameter.discrete(
    id="sensor-site",
    label="Sensor site",
    options=[("workbench", "Workbench"), ("window-sill", "Window sill")],
    default="workbench",
)

STORY = """# Overview

Measurements were collected once per minute over seven days.

@figure(figure-view-0)

# Daily data

The table below is the bundled daily aggregate used by the figure.
"""


def voltage_figure() -> Figure:
    fig = Figure(
        id="voltage-over-time",
        title="Mean voltage over time",
        caption="Daily averaging removes individual sensor jitter while preserving the discharge trend.",
        # Drawn at two thirds of the column, a little squarer than the default.
        size=pfig.Size(width=pfig.Percent(value=66), aspect=0.7),
        panels=[
            Panel(
                id="voltage-plot",
                data=DAILY.id,
                artists=[("mean-voltage", "Mean voltage")],
                x_axis=pfig.TimeAxis(label="Day", share_group="time", calendar="day"),
                y_axis=pfig.ContinuousAxis(label="Mean voltage", unit="V"),
            )
        ],
        forms=[pfig.Form(controls=[SENSOR_SITE.dropdown()])],
        datasets=[DAILY],
    )
    # The view the story places: the collection period, shaded.
    period = pfig.TimeRange(start="2026-08-01T00:00:00Z", end="2026-08-04T00:00:00Z")
    fig.view("figure-view-0").xlim(period.start, period.end).decorate(
        pfig.XSpan(range=period, label="Collection period"))
    return fig


def main() -> None:
    out = step(__file__)
    project = LimelightProject(
        title="Battery discharge check",
        subtitle="Seven day Arduino logger sample",
        description="A small Limelight project showing raw voltage readings, a daily aggregate, and a guided story.",
        authors=["Limelight examples"],
        created="2026-08-05",
        document_version="0.1",
        page=PageGeometry(margin_lr_mm=10.0),
    )
    project.add_metadata("publishdate", datetime(2026, 8, 8, 9, 30, tzinfo=timezone(timedelta(hours=1))))
    project.add_metadata("campaign", "bench-discharge-2026")
    project.add_metadata("sensor-count", 4)
    project.add_metadata("pipeline", "1.4.0", type="version")
    project.add_dataset(RAW)
    project.add_figure(voltage_figure())
    project.set_story_markdown(STORY)
    print(project.write(out))


if __name__ == "__main__":
    main()
