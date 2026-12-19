"""Read the saved prices and write the three datasets made from them."""

from __future__ import annotations

from common import dataset_path
from prices import datasets, read_prices

from limelight import write_dataset
from limelight.build import step


def main() -> None:
    step(__file__)
    for dataset in datasets(read_prices()):
        print(write_dataset(dataset, dataset_path(dataset.id)))


if __name__ == "__main__":
    main()
