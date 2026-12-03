"""Read the three raw CSVs and write the four datasets, each a dataset package."""

from __future__ import annotations

from common import dataset_package, run_here
from sources import datasets, read_bank_rate_history, read_fig1_hp, read_rpi_index

from limelight import write_dataset_package


def main() -> None:
    run_here()
    for source in datasets(read_fig1_hp(), read_bank_rate_history(), read_rpi_index()):
        print(write_dataset_package(source, dataset_package(source.id), overwrite=True))


if __name__ == "__main__":
    main()
