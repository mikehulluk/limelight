"""Assemble the gallery from its dataset packages, its figure packages and its story.

Every figure arrives compiled from its own build step: four drawn with
matplotlib, and two written with the builders - a categorical colorBy and a
calendar-month axis, which matplotlib has no equivalent of. Each package
brings the view the story places, and the first brings the control
parameter its dropdown sets.
"""

from __future__ import annotations

from common import DATASETS, FIGURE_IDS, REPORT, dataset_package, figure_package

from limelight import LimelightProject, PageGeometry
from limelight.build import output_path, run_here


def main() -> None:
    run_here(__file__)
    project = LimelightProject(
        title="Plot styling gallery",
        subtitle="Explicit colors, markers, linestyles, colorBy, and size legends",
        description=(
            "A small synthetic gallery demonstrating explicit artist styling: named/hex colors, "
            "line styles, markers, a continuous colorBy with a colorbar and size legend, and a "
            "categorical colorBy with per-category legend entries."
        ),
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=5.0),
        document_version="0.1",
    )
    for dataset_id in DATASETS:
        project.add_dataset_package(dataset_package(dataset_id))
    for figure_id in FIGURE_IDS:
        project.add_figure_package(figure_package(figure_id))
    project.set_story_markdown_file("story.md")
    print(project.write(output_path(REPORT), overwrite=True))


if __name__ == "__main__":
    main()
