"""Writing a report, `LL verify` and opening a package refuse the same
things: the writer runs the reader's checks before it writes anything."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pfig
import pytest

from limelight import AxisDataType, Figure, LimelightProject, Panel, TimeSeriesArtist, csv_dataset, mpl_subplots
from limelight.figure_package import FigurePackageError


def _project_drawing_a_missing_column() -> LimelightProject:
    project = LimelightProject(title="t", authors=["tests"])
    dataset = csv_dataset(id="d", arrays={"x": [1.0, 2.0], "y": [3.0, 4.0]})
    project.add_figure(Figure.line(id="f", title="F", data=dataset, x="x", artists=["nope"]))
    return project


@pytest.mark.parametrize("name", ["r.llf", "r.limelight"])
def test_a_figure_drawing_a_column_its_dataset_has_not_is_refused_before_writing(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="figure 'f'.*no column 'nope'"):
        _project_drawing_a_missing_column().write(tmp_path / name)
    assert not (tmp_path / name).exists()


def test_figure_documents_are_checked_against_the_datasets() -> None:
    with pytest.raises(ValueError, match="no column 'nope'"):
        _project_drawing_a_missing_column().figure_documents()


def test_write_pfig_refuses_it_as_a_figure_package_error(tmp_path: Path) -> None:
    dataset = csv_dataset(id="d", arrays={"x": [1.0, 2.0], "y": [3.0, 4.0]})
    figure = Figure.line(id="f", title="F", data=dataset, x="x", artists=["nope"])
    with pytest.raises(FigurePackageError, match="no column 'nope'"):
        figure.write_pfig(tmp_path / "f.pfig")
    assert not (tmp_path / "f.pfig").exists()


def test_a_captured_figure_still_writes(tmp_path: Path) -> None:
    fig, ax = mpl_subplots()
    ax.plot([0.0, 1.0], [1.0, 3.0])
    project = LimelightProject(title="t", authors=["tests"])
    project.add_figure(fig.configure(id="line", title="Line"))
    assert (project.write(tmp_path / "r.llf") / "project.json").is_file()


# --- a panel's x axis, whichever constructor made it ---------------------------


def _times() -> Any:
    import numpy as np

    times = np.array(["2024-01-01T00:00", "2024-01-02T00:00"], dtype="datetime64[ns]")
    return csv_dataset(id="ts", arrays={"t": times, "y": [1.0, 2.0], "z": [5.0, 6.0]}, x="t")


@pytest.mark.parametrize("x, axis", [("t", pfig.TimeAxis), ("z", pfig.ContinuousAxis)])
def test_a_panel_given_no_x_axis_takes_it_from_its_x_column_whoever_built_it(tmp_path: Path, x: str, axis) -> None:
    line = LimelightProject(title="t", authors=["tests"]).add_figure(
        Figure.line(id="f", title="F", data=_times(), x=x, artists=["y"]))
    project = LimelightProject(title="t", authors=["tests"])
    panels = project.add_figure(
        Figure(id="f", title="F", panels=[Panel(data="ts", x=x, artists=["y"])], datasets=[_times()]))
    assert type(line.panels[0].x) is axis
    assert panels.panels[0].x == line.panels[0].x
    project.write(tmp_path / "r.llf")


def test_every_panel_of_a_figure_takes_its_own_x_axis() -> None:
    plain = csv_dataset(id="n", arrays={"x": [1.0, 2.0], "y": [3.0, 4.0]})
    model = LimelightProject(title="t", authors=["tests"]).add_figure(Figure(
        id="f", title="F", datasets=[_times(), plain],
        panels=[Panel(data="ts", x="t", artists=["y"]), Panel(data="n", x="x", artists=["y"]),
                Panel(artists=[TimeSeriesArtist(data="ts", array="y")])]))
    assert [type(panel.x) for panel in model.panels] == [pfig.TimeAxis, pfig.ContinuousAxis, pfig.TimeAxis]


def test_a_panel_given_an_x_axis_keeps_it() -> None:
    model = LimelightProject(title="t", authors=["tests"]).add_figure(Figure(
        id="f", title="F", datasets=[_times()],
        panels=[Panel(data="ts", x="z", artists=["y"], x_axis=AxisDataType.continuous(label="Z", unit="m"))]))
    assert model.panels[0].x == pfig.ContinuousAxis(label="Z", unit="m")
