"""Writing a report, `LL verify` and opening a package refuse the same
things: the writer runs the reader's checks before it writes anything."""

from __future__ import annotations

from pathlib import Path

import pytest

from limelight import Figure, LimelightProject, csv_dataset, mpl_subplots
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
