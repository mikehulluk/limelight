"""Assemble the map example from its dataset package, the map and the story.

The map is written here with the builders. A GeoJSON layer names a file in
the package that no manifest lists, and a figure package cannot carry one
yet, so the map is not a figure package of its own; the data step writes the
GeoJSON, and this copies it into the report before zipping it.
"""

from __future__ import annotations

import shutil

from common import COUNTRIES, FOLDER, HERE, dataset_package, report_output, run_here

from limelight import (
    LimelightProject,
    MapSpec,
    PageGeometry,
    map_action_add_dataset_scatter,
    map_action_add_geojson_layer,
    map_action_set_limits,
)
from limelight.bundle import bundle


def main() -> None:
    run_here()
    project = LimelightProject(
        title="Wiki map skeleton",
        subtitle="Placeholder package for map example development",
        description="Barebones Limelight package for developing map-oriented stories and figures.",
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=5.0),
        document_version="0.1",
    )
    project.add_dataset_package(dataset_package("wiki-places"))

    project.add_map_figure(
        id="wiki-place-points",
        title="Wiki place coordinates",
        caption="Map of wiki place coordinates, colored by country.",
        map_specs=[
            MapSpec(
                id="wiki-place-map",
                title="Wiki places",
                caption="Geographic point layer for the wiki places dataset.",
                actions=[
                    map_action_add_geojson_layer(
                        id="nearby-countries",
                        path="data/countries.geojson",
                        label="Countries",
                        fill="#eeeeee",
                        stroke="#8a8a8a",
                        alpha=0.85,
                    ),
                    map_action_set_limits(
                        longitude_lower=-6.0,
                        longitude_upper=2.0,
                        latitude_lower=49.0,
                        latitude_upper=57.5,
                    ),
                    map_action_add_dataset_scatter(
                        id="wiki-place-map-points",
                        data="wiki-places",
                        longitude="longitude",
                        latitude="latitude",
                        label="Wiki places",
                        size_by="article-count",
                        color_by="country",
                    ),
                ],
            )
        ],
    )

    project.set_story_markdown(
        f"""
# Wiki Map Skeleton

This package is a placeholder for developing map-oriented Limelight functionality.

{project.story_figure("wiki-place-points")}

## Next Steps

The current figure includes a map spec backed by the wiki places latitude/longitude data. Map tiles, projections, labels, and geographic interaction can be added as the renderer settles.
""",
        base_dir=HERE,
    )
    # The GeoJSON goes in beside the data before the folder is zipped.
    folder = project.write_folder(FOLDER, overwrite=True)
    shutil.copyfile(COUNTRIES, folder / "data" / "countries.geojson")
    print(bundle(folder, report_output(), overwrite=True))


if __name__ == "__main__":
    main()
