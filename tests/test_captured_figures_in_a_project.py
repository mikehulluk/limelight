"""Captured figures in a report: what `LimelightProject` does with them.

Capturing itself - the calls, the package written, the figure drawn from
it - is pfig.mpl's, and tested there (pfig/tests/test_mpl_capture.py).
These are the report's side: a project adds a captured figure, its views
and the datasets it shares with other figures.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pfig
import pytest
from matplotlib.figure import Figure
from pfig.mpl import CapturingDataset

from limelight import LimelightProject, mpl_subplots
from limelight.reader import open_limelight
from limelight.runtime import LimelightRuntime
from limelight.checks import check_figures


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _write_and_render(project: LimelightProject, tmp_path: Path, figure_id: str) -> tuple[Figure, pfig.Figure]:
    from pfig.mpl.drawing import render_figure_view

    folder = tmp_path / "pkg.llf"
    project.write(folder)
    with open_limelight(folder) as package:
        manifest = package.manifest()
        check_figures(package.figures(), package.datasets())
        runtime = LimelightRuntime(package, manifest)
        figure = Figure()
        render_figure_view(runtime, figure, figure=figure_id)
        return figure, runtime.figures[figure_id].figure


def test_two_figures_sharing_a_dataset_register_it_once(tmp_path: Path) -> None:
    t = np.linspace(0.0, 1.0, 10)
    y = t**2
    shared = CapturingDataset()
    first, ax1 = mpl_subplots(dataset=shared)
    ax1.plot(t, y, name="y", x_name="t")
    second, ax2 = mpl_subplots(dataset=shared)
    ax2.scatter(t, y)

    project = LimelightProject(title="T", authors=["Test"])
    project.add_figure(first.configure(id="first", title="First"))
    project.add_figure(second.configure(id="second", title="Second"))
    assert second.dataset_id == "first-data"
    assert [dataset.id for dataset in project.datasets] == ["first-data"]
    assert second.name_for(y) == "y"


def test_view_builder_clips_regions_to_its_window(tmp_path: Path) -> None:
    fig, ax = mpl_subplots(2, 1)
    ax[0].plot([0.0, 1.0], [0.0, 1.0])
    ax[1].plot([0.0, 1.0], [1.0, 0.0])
    project = LimelightProject(title="T", authors=["Test"])
    project.add_figure(fig.configure(id="fig", title="Fig"))

    view = (
        fig.view("zoom")
        .xlim(0.1, 0.6)
        .shade_regions([(0.0, 0.2, "a"), (0.5, 0.9, "b"), (0.3, 0.4, "unlisted")], colors={"a": "#ff0000", "b": "#00ff00"}, y=(0.0, 1.0))
        .hline(0.5, label="half", panel=2)
    )
    model = project.add_view(view)
    assert model.id == "zoom"
    assert [action.panel for action in model.actions] == ["fig-plot", "fig-plot", "fig-plot", "fig-plot2"]
    assert model.actions[1].decoration.x_range == pfig.NumberRange(lower=0.1, upper=0.2)
    assert model.actions[2].decoration.x_range == pfig.NumberRange(lower=0.5, upper=0.6)
    assert fig.panel_ids() == ["fig-plot", "fig-plot2"]


def test_add_figure_without_id_or_title_is_refused() -> None:
    project = LimelightProject(title="T", authors=["Test"])
    fig, _ = mpl_subplots()
    with pytest.raises(ValueError, match="needs an id and a title"):
        project.add_figure(fig)
    with pytest.raises(TypeError, match="takes a Figure or a CapturingFigure"):
        project.add_figure(object())


def test_a_shared_dataset_takes_columns_captured_after_it_was_added(tmp_path: Path) -> None:
    t = np.linspace(0.0, 1.0, 4)
    shared = CapturingDataset()
    first, ax1 = mpl_subplots(dataset=shared)
    ax1.plot(t, t)
    project = LimelightProject(title="T", authors=["Test"])
    project.add_figure(first.configure(id="first", title="First"))
    second, ax2 = mpl_subplots(dataset=shared)
    ax2.plot(t, t * 3)
    project.add_figure(second.configure(id="second", title="Second"))
    assert [dataset.id for dataset in project.datasets] == ["first-data"]
    figure, _ = _write_and_render(project, tmp_path, "second")
    assert np.allclose(figure.axes[0].get_lines()[0].get_ydata(), t * 3)


def test_limelight_mpl_capture_is_pfig_mpl() -> None:
    import limelight
    import pfig.mpl

    assert limelight.mpl_capture is pfig.mpl
    assert limelight.mpl_subplots is pfig.mpl.subplots
    assert limelight.MplCaptureWarning is pfig.mpl.CaptureWarning
