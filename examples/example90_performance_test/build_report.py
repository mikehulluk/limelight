"""Assemble the performance test from its dataset packages, its figure packages and its story.

Each of the thirty figures arrives compiled from its own build step; the
Scenario dropdown they all share is declared here.
"""

from __future__ import annotations

from pathlib import Path

from common import dataset_package, figure_package, report_output, run_here
import perf
from perf import CHAPTER_SIZE, FIGURE_COUNT, POINT_COUNT, SCENARIOS, add_parameters, dataset_id

from limelight import LimelightProject, PageGeometry


def chapter_markdown(chapter_number: int, figure_ids: list[str], scenario_label: str) -> str:
    first = figure_ids[0].replace("performance-figure-", "")
    last = figure_ids[-1].replace("performance-figure-", "")
    return f"""
This chapter renders figures {first}-{last} together, each backed by a separate 10,000-row CSV source.

All plots share the same `perf-scenario` dropdown. Selecting a scenario in one figure changes the visible artists everywhere because the control writes to one shared Limelight parameter.

The active story preset starts this chapter in the **{scenario_label}** scenario. The synthetic signal combines:

$$
y_i(t) = A_i\\sin(\\omega_i t + \\phi_i) + B_i\\cos(\\nu_i t) + s(t) + \\epsilon_i(t)
$$

where $s(t)$ is the selected fake scenario and $\\epsilon_i(t)$ is deterministic jitter.
""".strip()


def figure_markdown(figure_id: str, figure_number: int) -> str:
    return f"""
`{figure_id}` is a single-figure stress page. It redraws one 10,000-point source with two visible line artists and one visible scatter artist for the selected scenario.

Use this page to compare against the chapter pages, which render six figures at once. With `limelight --debug-timing`, the log records CSV loading, point extraction, Matplotlib artist construction, markdown rendering, and story-step rendering times.
""".strip()


def add_story(project: LimelightProject, figure_ids: list[str]) -> None:
    sections = [
        f"""
# Performance Test Overview

This package is intentionally synthetic and heavy. It contains **{FIGURE_COUNT} figures**, each with **{POINT_COUNT:,} samples**, controlled by a shared Scenario dropdown.

The first screen renders three representative figures. Chapter pages render six figures at a time, and detail pages render one figure at a time. This makes it useful for comparing full story transitions, individual figure redraws, markdown rendering, and cached CSV reads.

Run with:

```text
limelight --debug-timing _build/examples/example90-performance-test.llf
```
""".strip(),
    ]

    for chapter_index in range(FIGURE_COUNT // CHAPTER_SIZE):
        start = chapter_index * CHAPTER_SIZE
        chapter_figure_ids = figure_ids[start:start + CHAPTER_SIZE]
        _, scenario_label = SCENARIOS[chapter_index % len(SCENARIOS)]
        sections.append(
            "\n\n".join(
                [
                    f"## Chapter {chapter_index + 1}: figures {start + 1:02d}-{start + CHAPTER_SIZE:02d}",
                    chapter_markdown(chapter_index + 1, chapter_figure_ids, scenario_label),
                    *[
                        project.story_figure(figure_id)
                        for figure_id in chapter_figure_ids
                    ],
                ]
            )
        )

        for offset, figure_id in enumerate(chapter_figure_ids, start=1):
            figure_number = start + offset
            sections.append(
                "\n\n".join(
                    [
                        f"### Detail: figure {figure_number:02d}",
                        figure_markdown(figure_id, figure_number),
                        project.story_figure(figure_id),
                        (
                            "Change the Scenario dropdown here, then navigate to another figure or chapter. "
                            "The visible scenario remains linked through the shared parameter."
                        ),
                    ]
                )
            )

    project.set_story_markdown("\n\n".join(sections), base_dir=Path(__file__).parent)


def main() -> None:
    run_here()
    project = LimelightProject(
        title="Performance test with linked 10k-point figures",
        subtitle="Synthetic stress package for Limelight rendering",
        description=(
            "Generated fake data for exercising story navigation, markdown rendering, "
            "plot rendering, CSV loading, and shared controls."
        ),
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=5.0),
        document_version="0.1",
    )
    add_parameters(project)
    figure_ids = []
    for figure_number in range(1, FIGURE_COUNT + 1):
        project.add_dataset_package(dataset_package(dataset_id(figure_number)))
        project.add_figure_package(figure_package(perf.figure_id(figure_number)))
        figure_ids.append(perf.figure_id(figure_number))
    add_story(project, figure_ids)
    print(project.write_archive(report_output(), overwrite=True))


if __name__ == "__main__":
    main()
