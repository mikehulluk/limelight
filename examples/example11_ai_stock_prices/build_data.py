"""Read the saved prices and write the three datasets, each a dataset package."""

from __future__ import annotations

from common import dataset_package
from prices import read_prices, sources

from limelight import write_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    for source in sources(read_prices()):
        print(write_dataset_package(source, dataset_package(source.id), overwrite=True))


if __name__ == "__main__":
    main()
