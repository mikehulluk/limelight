"""Write the places as a dataset package, and the countries' outline as GeoJSON."""

from __future__ import annotations

import json
from pathlib import Path

from common import COUNTRIES, dataset_package
from places import COUNTRIES_GEOJSON, places

from limelight import write_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    print(write_dataset_package(places(), dataset_package("wiki-places"), overwrite=True))
    Path(COUNTRIES).write_text(json.dumps(COUNTRIES_GEOJSON, indent=2), encoding="utf-8", newline="\n")
    print(COUNTRIES)


if __name__ == "__main__":
    main()
