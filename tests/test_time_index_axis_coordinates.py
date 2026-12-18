"""x taken from a table's index is in `lightspeed.axis_kind`'s coordinates,
the ones lightspeed draws a timeSeries artist in: a moment ("utc") or a day
("dates") is matplotlib's date number (days since 1970-01-01 UTC), the space
the UTC AxisLimits use; elapsed time stays in its unit on a number line. A
line artist and a timeSeries artist over the same index land on the same x.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from limelight import csv_dataset, Figure
from limelight.app import LimelightRuntime
from limelight.reader import LimelightError, open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import AxisDataType, Index, LimelightProject, array

# 2026-09-19T00:00:00Z = 1_789_776_000 s since the epoch = 20715 days.
_T0 = "2026-09-19T00:00:00Z"
_T0_DAYS = 1_789_776_000 / 86_400


def _points(tmp_path: Path, index, arrays=None, **figure) -> tuple[list[tuple[float, float]], str | None, dict]:
    project = LimelightProject(title="t", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays=arrays or {"y": [1.0, 2.0, 3.0]}, index=index))
    project.add_figure(Figure.line(id="f", title="f", data="src", x="", y=["y"], **figure))
    project.write(tmp_path / "pkg")
    with open_limelight(tmp_path / "pkg") as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets(manifest))
        runtime = LimelightRuntime(package, manifest)
        [artist] = runtime.figure_specs["f"]["axesSpecs"][0]["actions"]
        series = runtime.plot_series(artist)
    return series.points, series.x_kind, manifest["figures"][0]["axesSpecs"][0]["xAxis"]["dataType"]


def test_an_absolute_regular_time_index_is_in_days_since_the_epoch(tmp_path: Path) -> None:
    points, kind, axis = _points(tmp_path, Index.regular_time("1 ms", start=_T0))

    assert kind == "utc"
    assert axis == {"calendar": ""}
    assert points[0][0] == pytest.approx(_T0_DAYS)
    assert points[2][0] - points[0][0] == pytest.approx(2 * 0.001 / 86_400)


def test_a_relative_regular_time_index_stays_in_its_unit(tmp_path: Path) -> None:
    points, kind, axis = _points(tmp_path, Index.regular_time("2500 us"))

    assert kind == "elapsed us"
    assert axis == {"unit": "", "scale": "Linear"}
    assert [x for x, _ in points] == [0.0, 2500.0, 5000.0]


def test_an_irregular_datetime_index_is_in_days(tmp_path: Path) -> None:
    times = np.array(["2026-09-19T00:00:00", "2026-09-20T00:00:00", "2026-09-22T12:00:00"], dtype="datetime64[ns]")
    points, kind, _ = _points(
        tmp_path, Index.irregular_index_time("t"), arrays={"t": array(times, dtype="datetime"), "y": [1.0, 2.0, 3.0]},
    )

    assert kind == "utc"
    assert [x for x, _ in points] == pytest.approx([_T0_DAYS, _T0_DAYS + 1.0, _T0_DAYS + 3.5])


def test_a_daily_calendar_index_is_in_days_at_the_period_start(tmp_path: Path) -> None:
    # As before, only a time index infers a time axis; a calendar one asks.
    points, kind, axis = _points(
        tmp_path, Index.regular_calendar("2026-09-19", render_anchor="periodStart"),
        x_axis=AxisDataType.time_series(label="Day", calendar="CalendarDay"),
    )

    assert kind == "dates"
    assert [x for x, _ in points] == pytest.approx([_T0_DAYS, _T0_DAYS + 1.0, _T0_DAYS + 2.0])


def test_a_relative_index_on_a_time_axis_is_refused(tmp_path: Path) -> None:
    with pytest.raises(LimelightError, match="relative time index"):
        _points(tmp_path, Index.regular_time("1 ms"), x_axis=AxisDataType.time_series(label="Time"))
