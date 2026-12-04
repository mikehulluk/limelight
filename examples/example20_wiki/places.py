"""The wiki places and the outline of the countries around them, shared by the build steps."""

from __future__ import annotations

from limelight import Index, array, csv_dataset

COUNTRIES_GEOJSON = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"name": "Ireland"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-10.5, 51.4],
                        [-9.8, 54.4],
                        [-8.2, 55.4],
                        [-6.1, 55.2],
                        [-5.7, 53.1],
                        [-6.3, 51.5],
                        [-8.6, 51.2],
                        [-10.5, 51.4],
                    ]
                ],
            },
        },
        {
            "type": "Feature",
            "properties": {"name": "United Kingdom"},
            "geometry": {
                "type": "MultiPolygon",
                "coordinates": [
                    [
                        [
                            [-5.8, 50.0],
                            [-4.2, 51.4],
                            [-2.0, 51.0],
                            [0.2, 51.5],
                            [1.6, 52.9],
                            [1.0, 54.2],
                            [-0.8, 54.9],
                            [-2.9, 54.7],
                            [-4.7, 53.5],
                            [-5.8, 50.0],
                        ]
                    ],
                    [
                        [
                            [-6.3, 54.0],
                            [-5.3, 55.3],
                            [-4.9, 57.2],
                            [-3.0, 58.7],
                            [-1.0, 58.3],
                            [-1.7, 56.4],
                            [-3.0, 55.2],
                            [-4.7, 54.5],
                            [-6.3, 54.0],
                        ]
                    ],
                ],
            },
        },
        {
            "type": "Feature",
            "properties": {"name": "France"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-5.1, 48.5],
                        [-1.8, 51.1],
                        [2.4, 50.9],
                        [7.6, 48.7],
                        [7.1, 43.5],
                        [3.0, 42.3],
                        [-1.6, 43.2],
                        [-5.1, 48.5],
                    ]
                ],
            },
        },
        {
            "type": "Feature",
            "properties": {"name": "Belgium and Netherlands"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [2.5, 49.5],
                        [6.2, 49.9],
                        [7.2, 53.4],
                        [5.0, 53.8],
                        [3.1, 51.4],
                        [2.5, 49.5],
                    ]
                ],
            },
        },
    ],
}


def places():
    """The places the map marks, with their coordinates and article counts."""
    return csv_dataset(
        id="wiki-places",
        title="Wiki places",
        index=Index.no_index(),
        arrays={
            "name": array(
                ["Greenwich", "British Library", "Edinburgh Castle", "Cardiff Castle"],
                dtype="text",
                label="Place",
                nullable=False,
            ),
            "longitude": array(
                [-0.0015, -0.1275, -3.2008, -3.1817],
                dtype="double",
                label="Longitude",
                unit="deg",
                nullable=False,
            ),
            "latitude": array(
                [51.4769, 51.5299, 55.9486, 51.4816],
                dtype="double",
                label="Latitude",
                unit="deg",
                nullable=False,
            ),
            "article-count": array(
                [12, 24, 18, 9],
                dtype="double",
                label="Article count",
                nullable=False,
            ),
            "country": array(
                ["England", "England", "Scotland", "Wales"],
                dtype="category",
                label="Country",
                nullable=False,
            ),
        },
    )
