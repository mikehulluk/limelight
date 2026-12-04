"""Assemble the map example from its dataset package, the map and the story.

The map is written here with the builders: a figure package cannot carry
the GeoJSON file its layer draws, so the map is not a figure step of its
own. The data step writes the GeoJSON; writing the report copies it in.
"""

from __future__ import annotations

from common import COUNTRIES, REPORT, dataset_package

from limelight import (
    Figure,
    LimelightProject,
    MapSpec,
    PageGeometry,
    map_action_add_dataset_scatter,
    map_action_add_geojson_layer,
    map_action_set_limits,
)
from limelight.build import output_path, run_here


def main() -> None:
    run_here(__file__)
    project = LimelightProject(
        title="Wiki map skeleton",
        subtitle="Placeholder package for map example development",
        description="Barebones Limelight package for developing map-oriented stories and figures.",
        authors=["Limelight examples"],
        page=PageGeometry.paged(margin_lr_mm=5.0),
        document_version="0.1",
    )
    wiki_map = Figure(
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
                        file=COUNTRIES,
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
        datasets=[dataset_package("wiki-places")],
    )
    project.add_figure(wiki_map)
    project.add_figure_view(wiki_map.view(id=wiki_map.id))
    project.set_story_markdown_file("story.md")
    print(project.write(output_path(REPORT), overwrite=True))


if __name__ == "__main__":
    main()
