"""Assemble the report from its figure packages and its story.

The photograph's figure holds its own copy of the picture; the spectrogram's
refers to the signal's dataset, which the report adds first.
"""

from __future__ import annotations

from common import FIGURE_PACKAGES, REPORT, SIGNAL_DATASET

from limelight import LimelightProject
from limelight.build import output_path, run_here


def main() -> None:
    run_here(__file__)
    project = LimelightProject(
        title="Images",
        subtitle="A photograph, and a spectrogram over its signal",
        authors=["Limelight examples"],
    )
    project.add_dataset(SIGNAL_DATASET)
    for package in FIGURE_PACKAGES:
        project.add_figure_package(package)
    project.set_story_markdown_file("story.md")
    print(project.write(output_path(REPORT), overwrite=True))


if __name__ == "__main__":
    main()
