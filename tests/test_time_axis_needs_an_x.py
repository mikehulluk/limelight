"""A line on a time axis takes its x from its table's x column, so that
column has to put rows at moments or on a calendar. This is the mistake
example00 shipped with: a calendar axis over a table without x, which drew
row numbers as dates and crashed the app on the first one."""

from __future__ import annotations

from pathlib import Path

import pytest
import seriessource as ss

from limelight import Figure, csv_dataset
from limelight.reader import LimelightError, open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import AxisDataType, LimelightProject


def _package(tmp_path: Path, *, line_x: str = "", **x) -> dict:
    project = LimelightProject(title="Time axis", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0, 2.0], "y": [1.0, 2.0, 3.0]}, **x))
    project.add_figure(Figure.line(
        id="fig", title="Fig", data="src", x=line_x, artists=["y"],
        x_axis=AxisDataType.time_series(label="Day", calendar="CalendarDay"),
    ))
    project.write(tmp_path / "pkg.llf")
    with open_limelight(tmp_path / "pkg.llf") as package:
        return package.manifest_json()


def _validate(tmp_path: Path, manifest: dict) -> None:
    validate_manifest_semantics(manifest, open_limelight(tmp_path / "pkg.llf").datasets(), open_limelight(tmp_path / "pkg.llf").figures())


def test_a_calendar_axis_over_a_table_without_x_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(LimelightError, match="has no x column: a time axis places moments and days"):
        _validate(tmp_path, _package(tmp_path))


def test_a_range_of_days_satisfies_it(tmp_path: Path) -> None:
    _validate(tmp_path, _package(tmp_path, x=ss.Range("2026-08-01", "1 day")))


def test_a_column_of_numbers_the_line_names_is_refused(tmp_path: Path) -> None:
    # With xOverride the table's x is not consulted; the column named is, and a time axis places no numbers.
    with pytest.raises(LimelightError, match="column 't' of dataset 'src' is double, and a time axis places"):
        _validate(tmp_path, _package(tmp_path, line_x="t"))


def test_elapsed_time_is_not_a_calendar(tmp_path: Path) -> None:
    # ss.axis_kind says "elapsed s" for numbers in seconds: no moment to put on a calendar.
    manifest = _package(tmp_path, x=ss.Range(0, 1), x_column=ss.Column("time", "double", unit="s"))
    with pytest.raises(LimelightError, match="elapsed"):
        _validate(tmp_path, manifest)


def test_a_range_of_moments_satisfies_it(tmp_path: Path) -> None:
    _validate(tmp_path, _package(tmp_path, x=ss.Range("2026-08-01T00:00:00Z", "24 h")))
