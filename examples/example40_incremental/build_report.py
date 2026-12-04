"""Assemble the report from its figure packages and its story.

No figure is drawn here and no data is read: each figure arrives compiled,
from its own build step, and the readings arrive as their dataset package,
added before the figures that plot them. The report is written as a
bundle, a `.limelight` zip, with the readings copied in from where their
dataset package names them; the build proofs it with `LL pdf`.
"""

from __future__ import annotations

from common import FIGURE_PACKAGES, READINGS_PACKAGE, REPORT

from limelight import LimelightProject
from limelight.build import output_path, run_here


def main() -> None:
    run_here(__file__)
    project = LimelightProject(
        title="A day of readings",
        subtitle="Built one figure at a time",
        authors=["Limelight examples"],
    )
    project.add_dataset_package(READINGS_PACKAGE)
    for package in FIGURE_PACKAGES:
        project.add_figure_package(package)
    project.set_story_markdown_file("story.md")
    print(project.write(output_path(REPORT), overwrite=True))


if __name__ == "__main__":
    main()
