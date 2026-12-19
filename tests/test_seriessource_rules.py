"""Rules of the move onto seriessource (15.1-15.4) not covered elsewhere:
an old package is refused with "rebuild", a line breaks where a part does
not join the one before, and a figure that cannot be drawn says so in its
place, naming its dataset."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest
import seriessource as ss

from limelight import Figure, read_dataset, write_dataset
from limelight.app import LimelightRuntime
from limelight.errors import LimelightError
from limelight.reader import open_limelight
from limelight.writer import LimelightProject, TimeSeriesArtist, csv_dataset


def _two_part_recording(folder: Path, *, second_start: str) -> Path:
    """A table of two CSV parts, each with its own range of moments one second apart."""
    parts = []
    for number, start in enumerate(("2026-12-18T09:00:00Z", second_start)):
        with ss.RecordingWriter(folder / f"p{number}.csv", id="p") as out:
            out.table("p", step="1 s", start=start, columns=[ss.Column("y", "double")])
            out.write("p", {"y": np.arange(3.0) + 10 * number})
        [part] = out.spec.tables[0].parts
        parts.append(part)
    table = ss.Table("p", columns=out.spec.tables[0].columns, parts=parts, x="time")
    path = folder / "p.ssrec"
    ss.RecordingSpec("p", tables=[table]).checked().save(path)
    return path


def _line_points(tmp_path: Path, ssrec: Path) -> list[tuple[float, float]]:
    project = LimelightProject(title="t", authors=["Test"])
    project.add_dataset(read_dataset(ssrec))
    project.add_figure(Figure.line(id="f", title="f", data="p", x="", artists=["y"]))
    project.write(tmp_path / "pkg.llf")
    with open_limelight(tmp_path / "pkg.llf") as package:
        runtime = LimelightRuntime(package, package.manifest())
        [artist] = runtime.figures["f"].figure.panels[0].artists
        return runtime.plot_series(artist).points


def test_a_line_breaks_where_a_part_does_not_join(tmp_path: Path) -> None:
    points = _line_points(tmp_path, _two_part_recording(tmp_path, second_start="2026-12-18T10:00:00Z"))
    assert len(points) == 7
    assert np.isnan(points[3][0]) and np.isnan(points[3][1])
    assert [y for _, y in points if not np.isnan(y)] == [0.0, 1.0, 2.0, 10.0, 11.0, 12.0]


def test_a_line_runs_on_where_a_part_joins(tmp_path: Path) -> None:
    points = _line_points(tmp_path, _two_part_recording(tmp_path, second_start="2026-12-18T09:00:03Z"))
    assert len(points) == 6 and not any(np.isnan(y) for _, y in points)


def test_a_figure_that_cannot_be_drawn_names_its_dataset(tmp_path: Path) -> None:
    # The app and the PDF show this message in the figure's place.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from matplotlib.figure import Figure as MplFigure

    from limelight.figure_render import render_figure_view

    project = LimelightProject(title="t", authors=["Test"])
    project.add_dataset(read_dataset(write_dataset(csv_dataset(id="d", columns={"y": [1.0, 2.0, 3.0]}), tmp_path / "d.ssrec")))
    project.add_figure(Figure.line(id="f", title="f", data="d", x="unused", artists=[TimeSeriesArtist(data="d", array="y")]))
    folder = project.write(tmp_path / "pkg.llf")
    csv = tmp_path / "d.csv"
    csv.write_text(csv.read_text().replace("2.0", "7.0"))
    with open_limelight(folder) as package:
        runtime = LimelightRuntime(package, package.manifest())
        try:
            with pytest.raises(LimelightError, match=r"^d: block 0 of .*d\.csv"):
                render_figure_view(runtime, MplFigure(), "f")
        finally:
            runtime.close()
