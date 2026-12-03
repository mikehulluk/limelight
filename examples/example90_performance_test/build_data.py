"""Generate each figure's 10,000 rows, once, as a dataset package of its own."""

from __future__ import annotations

from common import dataset_package, run_here
from perf import FIGURE_COUNT, dataset_id, source

from limelight import write_dataset_package


def main() -> None:
    run_here()
    for figure_number in range(1, FIGURE_COUNT + 1):
        print(write_dataset_package(source(figure_number), dataset_package(dataset_id(figure_number)), overwrite=True))


if __name__ == "__main__":
    main()
