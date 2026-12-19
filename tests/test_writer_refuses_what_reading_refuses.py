"""Writing a report, `LL verify` and opening a package refuse the same
things: the writer runs the reader's checks before it writes anything."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pfig
import pytest

from limelight import AxisDataType, Figure, LimelightProject, Panel, TimeSeriesArtist, cli, csv_dataset, mpl_subplots
from limelight.app import LimelightRuntime
from limelight.figure_package import FigurePackageError
from limelight.errors import LimelightError
from limelight.reader import open_limelight


def _project_drawing_a_missing_column() -> LimelightProject:
    project = LimelightProject(title="t", authors=["tests"])
    dataset = csv_dataset(id="d", columns={"x": [1.0, 2.0], "y": [3.0, 4.0]})
    project.add_figure(Figure.line(id="f", title="F", data=dataset, x="x", artists=["nope"]))
    return project


@pytest.mark.parametrize("name", ["r.llf", "r.limelight"])
def test_a_figure_drawing_a_column_its_dataset_has_not_is_refused_before_writing(tmp_path: Path, name: str) -> None:
    with pytest.raises(LimelightError, match="figure 'f'.*no column 'nope'"):
        _project_drawing_a_missing_column().write(tmp_path / name)
    assert not (tmp_path / name).exists()


def test_write_pfig_refuses_it_as_a_figure_package_error(tmp_path: Path) -> None:
    dataset = csv_dataset(id="d", columns={"x": [1.0, 2.0], "y": [3.0, 4.0]})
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
    return csv_dataset(id="ts", columns={"t": times, "y": [1.0, 2.0], "z": [5.0, 6.0]}, x="t")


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
    plain = csv_dataset(id="n", columns={"x": [1.0, 2.0], "y": [3.0, 4.0]})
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


# --- the story: one check, for writing, verify and opening -------------------


def _line(figure_id: str = "f") -> Figure:
    dataset = csv_dataset(id="d", columns={"x": [1.0, 2.0], "y": [3.0, 4.0]})
    return Figure.line(id=figure_id, title="F", data=dataset, x="x", artists=["y"])


def _story_report(tmp_path: Path, story: str) -> Path:
    project = LimelightProject(title="t", authors=["tests"])
    project.add_figure(_line())
    project.set_story_markdown(story, base_dir=tmp_path)
    return project.write(tmp_path / "r.llf")


def test_a_story_image_that_is_not_a_declared_asset_is_refused_by_verify_and_opening(tmp_path, capsys) -> None:
    package = _story_report(tmp_path, "# Story\n")
    assert cli.main(["verify", str(package)]) == 0
    # A package changed by hand after it was written.
    (package / "story" / "index.md").write_text("![x](assets/images/nope.png)\n", encoding="utf-8")
    assert cli.main(["verify", str(package)]) == 1
    assert "references image 'assets/images/nope.png', which is not a declared asset" in capsys.readouterr().out
    with open_limelight(package) as opened:
        with pytest.raises(LimelightError, match="not a declared asset"):
            opened.checked()
        with pytest.raises(LimelightError, match="not a declared asset"):
            LimelightRuntime(opened, opened.manifest())


def test_a_story_places_a_figure_with_no_views_by_the_figures_id(tmp_path: Path) -> None:
    # Its document holds one plain view named after it, as write_pfig's does.
    package = _story_report(tmp_path, "@figure(f)\n")
    assert cli.main(["verify", str(package)]) == 0
    with open_limelight(package) as opened:
        manifest, _ = opened.checked()
        assert LimelightRuntime(opened, manifest).story_figure_view_ids == ["f"]


def test_a_figure_with_views_of_its_own_is_not_placed_by_its_id(tmp_path: Path) -> None:
    project = LimelightProject(title="t", authors=["tests"])
    figure = _line()
    project.add_figure(figure)
    project.add_figure_view(figure.view(id="zoom").xlim(0.0, 0.5))
    project.set_story_markdown("@figure(f)\n", base_dir=tmp_path)
    with pytest.raises(LimelightError, match="'f' is a figure"):
        project.write(tmp_path / "r.llf")
