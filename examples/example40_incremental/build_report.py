"""Assemble the report from its figure packages and its story.

No figure is drawn here and no data is read: each figure arrives compiled,
from its own build step, and the readings arrive as their dataset package,
added before the figures that plot them. The report is a `.llf.local`, since
the readings are still a local file; `LL pdf` proofs it as it is, and
`LL bundle` makes the self-contained `.llf` to send on.
"""

from __future__ import annotations

from common import FIGURE_PACKAGES, READINGS_PACKAGE, REPORT, run_here

from limelight import LimelightProject


def main() -> None:
    run_here()
    project = LimelightProject(
        title="A day of readings",
        subtitle="Built one figure at a time",
        authors=["Limelight examples"],
    )
    project.add_dataset_package(READINGS_PACKAGE)
    for package in FIGURE_PACKAGES:
        project.add_figure_package(package)
    project.set_story_markdown_file("story.md")
    print(project.write_folder(REPORT, overwrite=True))


if __name__ == "__main__":
    main()
