"""Read the saved prices and write the three datasets, each a dataset."""

from __future__ import annotations

from common import dataset_path
from prices import read_prices, sources

from limelight import write_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    for source in sources(read_prices()):
        print(write_dataset(source, dataset_path(source.id), overwrite=True))


if __name__ == "__main__":
    main()
