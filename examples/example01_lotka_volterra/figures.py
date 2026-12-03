"""The two kinds of figure the walkthrough draws, for any simulation: populations over time, and a phase plot."""

from __future__ import annotations

from common import dataset_package

from limelight import CapturingFigure, mpl_subplots, read_dataset_package


def simulation(dataset_id: str):
    return read_dataset_package(dataset_package(dataset_id))


def populations_figure(dataset_id: str, *, id: str, title: str, caption: str) -> CapturingFigure:
    run = simulation(dataset_id)
    fig, ax = mpl_subplots()
    ax.plot(run["time"], run["prey"], label="Prey")
    ax.plot(run["time"], run["predator"], label="Predator")
    ax.set_xlabel("Time (cycles)")
    ax.set_ylabel("Population")
    ax.legend()
    return fig.configure(id=id, title=title, caption=caption)


def phase_figure(dataset_id: str, *, id: str, title: str, caption: str) -> CapturingFigure:
    run = simulation(dataset_id)
    fig, ax = mpl_subplots()
    ax.plot(run["prey"], run["predator"], label="Trajectory")
    ax.set_xlabel("Prey population")
    ax.set_ylabel("Predator population")
    ax.legend()
    return fig.configure(id=id, title=title, caption=caption)
