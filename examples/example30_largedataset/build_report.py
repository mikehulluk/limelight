"""Assemble the report from the series' dataset package, the figure package and the story.

The report is written as a bundle, a `.limelight` zip, with the series
copied in from where its dataset package names it.
"""

from __future__ import annotations

from common import FIGURE_PACKAGE, REPORT, SERIES_PACKAGE

from limelight import LimelightProject, PageGeometry
from limelight.build import output_path, run_here


def main() -> None:
    run_here(__file__)
    project = LimelightProject(
        title="Large dataset envelope rendering",
        subtitle="50,000,000-point HDF5 series rendered via the largeseries LOD cache",
        description=(
            "Generated fake data for exercising the largeseries min/max LOD pyramid cache "
            "end-to-end: authoring an hdf source, a timeSeries artist, and live pan/zoom "
            "re-leveling in the Qt app."
        ),
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=5.0),
        document_version="0.1",
    )
    project.add_dataset_package(SERIES_PACKAGE)
    project.add_figure_package(FIGURE_PACKAGE)
    project.set_story_markdown_file("story.md")
    print(project.write(output_path(REPORT), overwrite=True))


if __name__ == "__main__":
    main()
