"""Read the three raw CSVs and write the four datasets, each a dataset package."""

from __future__ import annotations

from common import dataset_package
from sources import datasets, read_bank_rate_history, read_fig1_hp, read_rpi_index

from limelight import write_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    for source in datasets(read_fig1_hp(), read_bank_rate_history(), read_rpi_index()):
        print(write_dataset_package(source, dataset_package(source.id), overwrite=True))


if __name__ == "__main__":
    main()
