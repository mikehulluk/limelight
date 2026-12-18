"""Rules of the move onto seriessource (15.1-15.4) not covered elsewhere:
an old package is refused with "rebuild", a line breaks where a part does
not join the one before, and a figure that cannot be drawn says so in its
place, naming its dataset."""

from __future__ import annotations

import os
import re
from pathlib import Path

import numpy as np
import pytest
import seriessource as ss

from limelight import Figure, read_dataset, write_dataset
from limelight.app import LimelightRuntime
from limelight.reader import LimelightError, open_limelight
from limelight.writer import LimelightProject, TimeSeriesArtist, csv_dataset


def _two_part_recording(folder: Path, *, second_start: str) -> Path:
    """A regularTime table of two CSV parts, one second apart within each."""
    parts = []
    for number, start in enumerate(("2026-12-18T09:00:00Z", second_start)):
        with ss.RecordingWriter(folder / f"p{number}.csv", id="p") as out:
            out.table("p", time=ss.RegularTime(start, "1 s"), columns=[ss.Column("y", "double")])
            out.write("p", {"y": np.arange(3.0) + 10 * number})
        [part] = out.spec.tables[0].parts
        parts.append(ss.Part(part.arrays, start=None if number == 0 else start, row_count=part.row_count))
    table = ss.Table("p", ss.RegularTime("2026-12-18T09:00:00Z", "1 s"), [ss.Column("y", "double")], parts)
    path = folder / "p.ssrec"
    ss.RecordingSpec("p", [table]).checked().save(path)
    return path


def _line_points(tmp_path: Path, ssrec: Path) -> list[tuple[float, float]]:
    project = LimelightProject(title="t", authors=["Test"])
    project.add_dataset(read_dataset(ssrec))
    project.add_figure(Figure.line(id="f", title="f", data="p", x="", y=["y"]))
    project.write(tmp_path / "pkg.llf")
    with open_limelight(tmp_path / "pkg.llf") as package:
        runtime = LimelightRuntime(package, package.manifest_json())
        [artist] = runtime.figure_specs["f"]["axesSpecs"][0]["actions"]
        return runtime.plot_series(artist).points


def test_a_line_breaks_where_a_part_does_not_join(tmp_path: Path) -> None:
    points = _line_points(tmp_path, _two_part_recording(tmp_path, second_start="2026-12-18T10:00:00Z"))
    assert len(points) == 7
    assert np.isnan(points[3][0]) and np.isnan(points[3][1])
    assert [y for _, y in points if not np.isnan(y)] == [0.0, 1.0, 2.0, 10.0, 11.0, 12.0]


def test_a_line_runs_on_where_a_part_joins(tmp_path: Path) -> None:
    points = _line_points(tmp_path, _two_part_recording(tmp_path, second_start="2026-12-18T09:00:03Z"))
    assert len(points) == 6 and not any(np.isnan(y) for _, y in points)


def test_an_old_package_is_refused_with_rebuild(tmp_path: Path) -> None:
    project = LimelightProject(title="t", authors=["Test"])
    project.add_dataset(csv_dataset(id="d", arrays={"y": [1.0]}))
    folder = project.write(tmp_path / "pkg.llf")
    dhall = folder / "project.dhall"
    text = re.sub(r', datasets =\s*\[\s*"datasets/d.ssrec"\s*\]', ", sources = [] : List {}", dhall.read_text())
    assert "sources" in text
    dhall.write_text(text, "utf-8")
    with open_limelight(folder) as package:
        with pytest.raises(LimelightError, match="rebuild"):
            package.datasets()


def test_a_figure_that_cannot_be_drawn_names_its_dataset(tmp_path: Path) -> None:
    # The app and the PDF show this message in the figure's place.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from matplotlib.figure import Figure as MplFigure

    from limelight.qt_app import _render_figure_view_to_matplotlib_figure

    project = LimelightProject(title="t", authors=["Test"])
    project.add_dataset(read_dataset(write_dataset(csv_dataset(id="d", arrays={"y": [1.0, 2.0, 3.0]}), tmp_path / "d.ssrec")))
    project.add_figure(Figure.line(id="f", title="f", data="d", x="unused", y=[],
                                   time_series=[TimeSeriesArtist(data="d", array="y")]))
    folder = project.write(tmp_path / "pkg.llf")
    csv = tmp_path / "d.csv"
    csv.write_text(csv.read_text().replace("2.0", "7.0"))
    with open_limelight(folder) as package:
        runtime = LimelightRuntime(package, package.manifest_json())
        try:
            with pytest.raises(LimelightError, match=r"^d: block 0 of .*d\.csv"):
                _render_figure_view_to_matplotlib_figure(runtime, MplFigure(), "f")
        finally:
            runtime.close()
