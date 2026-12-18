"""Assemble the report from the logs' dataset, its figure package and its story."""

from __future__ import annotations

from common import FIGURE_PACKAGE, LOGS_PACKAGE, REPORT

from limelight import LimelightProject
from limelight.build import output_path, run_here


def main() -> None:
    run_here(__file__)
    project = LimelightProject(
        title="A rig's logs",
        subtitle="A dataset scanned from files that grow",
        authors=["Limelight examples"],
    )
    project.add_dataset(LOGS_PACKAGE)
    project.add_figure_package(FIGURE_PACKAGE)
    project.set_story_markdown_file("story.md")
    print(project.write(output_path(REPORT), overwrite=True))


if __name__ == "__main__":
    main()
