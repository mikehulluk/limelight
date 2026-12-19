"""Generate each figure's 10,000 rows, once, as a dataset of its own."""

from __future__ import annotations

from common import dataset_path
from perf import FIGURE_COUNT, dataset_id, source

from limelight import write_dataset
from limelight.build import step


def main() -> None:
    step(__file__)
    for figure_number in range(1, FIGURE_COUNT + 1):
        print(write_dataset(source(figure_number), dataset_path(dataset_id(figure_number))))


if __name__ == "__main__":
    main()
