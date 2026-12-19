"""A line's x is in lightspeed's axis coordinates (`lightspeed.axis_x`), the
ones lightspeed draws a timeSeries artist in: a moment ("utc") or a day
("dates") is matplotlib's date number (days since 1970-01-01 UTC), the space
the UTC AxisLimits use; elapsed time stays in its unit on a number line. A
line artist and a timeSeries artist over the same table land on the same x,
and a date or datetime column a line or scatter names is placed the same
way, whichever column it is.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pfig
import pytest
import seriessource as ss

from limelight import Figure, csv_dataset
from limelight.app import LimelightRuntime
from limelight.reader import LimelightError, open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import AxisDataType, LimelightProject, array

# 2026-09-19T00:00:00Z = 1_789_776_000 s since the epoch = 20715 days.
_T0 = "2026-09-19T00:00:00Z"
_T0_DAYS = 1_789_776_000 / 86_400


def _points(tmp_path: Path, arrays=None, *, line_x: str = "", **figure_and_x) -> tuple[list, dict]:
    x = {key: figure_and_x.pop(key) for key in ("x", "x_column") if key in figure_and_x}
    project = LimelightProject(title="t", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays=arrays or {"y": [1.0, 2.0, 3.0]}, **x))
    project.add_figure(Figure.line(id="f", title="f", data="src", x=line_x, artists=["y"], **figure_and_x))
    project.write(tmp_path / "pkg.llf")
    with open_limelight(tmp_path / "pkg.llf") as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets(), package.figures())
        runtime = LimelightRuntime(package, manifest)
        [panel] = runtime.figures["f"].figure.panels
        series = runtime.plot_series(panel.artists[0])
    return series.points, panel.x


def test_a_range_of_moments_is_in_days_since_the_epoch(tmp_path: Path) -> None:
    points, axis = _points(tmp_path, x=ss.Range(_T0, "1 ms"))

    assert isinstance(axis, pfig.TimeAxis) and axis.calendar is None
    assert points[0][0] == pytest.approx(_T0_DAYS)
    assert points[2][0] - points[0][0] == pytest.approx(2 * 0.001 / 86_400)


def test_elapsed_time_stays_in_its_unit(tmp_path: Path) -> None:
    points, axis = _points(tmp_path, x=ss.Range(0, 2500), x_column=ss.Column("time", "double", unit="us"))

    assert isinstance(axis, pfig.ContinuousAxis) and axis.unit is None and axis.scale is None
    assert [x for x, _ in points] == [0.0, 2500.0, 5000.0]


def test_a_stored_datetime_x_is_in_days(tmp_path: Path) -> None:
    times = np.array(["2026-09-19T00:00:00", "2026-09-20T00:00:00", "2026-09-22T12:00:00"], dtype="datetime64[ns]")
    points, _ = _points(tmp_path, {"t": array(times, dtype="datetime"), "y": [1.0, 2.0, 3.0]}, x="t")

    assert [x for x, _ in points] == pytest.approx([_T0_DAYS, _T0_DAYS + 1.0, _T0_DAYS + 3.5])


def test_a_range_of_days_is_in_days_at_the_period_start(tmp_path: Path) -> None:
    points, _ = _points(tmp_path, x=ss.Range("2026-09-19", "1 day"),
                        x_axis=AxisDataType.time_series(label="Day", calendar="CalendarDay"))

    assert [x for x, _ in points] == pytest.approx([_T0_DAYS, _T0_DAYS + 1.0, _T0_DAYS + 2.0])


def test_a_date_column_a_line_names_is_in_days_too(tmp_path: Path) -> None:
    # Not the table's x: placed as lightspeed places dates, never as day ordinals.
    days = [date(2026, 9, 19), date(2026, 9, 21), date(2026, 9, 20)]
    points, _ = _points(tmp_path, {"day": array(days, dtype="date"), "y": [1.0, 2.0, 3.0]}, line_x="day",
                        x_axis=AxisDataType.time_series(label="Day", calendar="CalendarDay"))

    assert [x for x, _ in points] == [_T0_DAYS, _T0_DAYS + 2.0, _T0_DAYS + 1.0]


def test_a_range_of_months_is_at_each_month_start(tmp_path: Path) -> None:
    points, _ = _points(tmp_path, x=ss.Range("2024-01", "1 month"), x_column=ss.Column("month", "calendarPeriod"),
                        x_axis=AxisDataType.time_series(label="Month", calendar="CalendarDay"))

    days = (np.array(["2024-01-01", "2024-02-01", "2024-03-01"], dtype="datetime64[D]") - np.datetime64("1970-01-01"))
    assert [x for x, _ in points] == days.astype(float).tolist()


def test_elapsed_time_on_a_time_axis_is_refused(tmp_path: Path) -> None:
    with pytest.raises(LimelightError, match="elapsed"):
        _points(tmp_path, x=ss.Range(0, 1), x_column=ss.Column("time", "double", unit="ms"),
                x_axis=AxisDataType.time_series(label="Time"))
