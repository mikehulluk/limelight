"""Read the saved prices and write the three datasets made from them."""

from __future__ import annotations

from common import dataset_path
from prices import datasets, read_prices

from limelight import write_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    for dataset in datasets(read_prices()):
        print(write_dataset(dataset, dataset_path(dataset.id), overwrite=True))


if __name__ == "__main__":
    main()
