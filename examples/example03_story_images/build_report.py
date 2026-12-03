"""Build the story-images example.

Unlike the other examples, this one does not generate its story in Python. The
story lives at `story/index.md` with its images beside
it, exactly as an author would keep them, and the build reads that file. That
is the point of the example: the source tree is editable in any Markdown
editor, and everything Limelight does to the images happens on the way into the
package.
"""

from __future__ import annotations

import sys
from pathlib import Path

from limelight.writer import ImageWidth, LimelightProject, PageGeometry, SourceProvenance

HERE = Path(__file__).resolve().parent
STORY = HERE / "story" / "index.md"


def build_project() -> LimelightProject:
    project = LimelightProject(
        title="Story Images",
        subtitle="Photographs and diagrams inside a story document",
        authors=["Limelight Examples"],
        page=PageGeometry.paged(margin_lr_mm=10.0),
        description="How images are authored, converted and numbered in a Limelight story.",
    )

    # Most images need no declaration at all - the story is the dependency
    # list, and discovery walks it. This one is declared to pin its id, so the
    # anchor a cross-reference points at cannot change if the file is renamed,
    # and to record where the picture came from.
    project.add_image(
        id="bench-rig",
        source_path=STORY.parent / "images" / "bench-rig.jpg",
        # Drawn at 90mm wherever it appears, without every reference repeating
        # the number. Unrelated to max_width, which is about stored quality.
        display_width=ImageWidth.millimetres(90),
        provenance=SourceProvenance(
            origin="Synthetic image generated for this example.",
            release_date="2026-09-09",
        ),
    )

    project.set_story_markdown_file(STORY)
    return project


def main() -> None:
    # The path the build gives, else beside the story.
    output = sys.argv[1] if len(sys.argv) > 1 else HERE / "_build" / "report.limelight"
    build_project().write_archive(output, overwrite=True)
    print(output)


if __name__ == "__main__":
    main()
