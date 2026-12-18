"""The composite signal, its filtered outputs and both spectra, each written once as a dataset (an .ssrec beside its CSV)."""

from __future__ import annotations

from common import dataset_path
from signals import build_bode, build_input_bode, build_signal

from limelight import Index, array, csv_dataset, write_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    signal = build_signal()
    datasets = [
        csv_dataset(
            id="composite-signal",
            title="Composite sinusoidal signal",
            arrays={name: array(values.tolist(), dtype="double") for name, values in signal.items()},
            index=Index.regular_time("2500 us"),
        ),
        csv_dataset(
            id="filter-bode",
            title="Filter frequency responses",
            arrays={name: array(values.tolist(), dtype="double") for name, values in build_bode().items()},
            index=Index.no_index(),
        ),
        csv_dataset(
            id="input-signal-bode",
            title="Original signal Bode-style spectrum",
            arrays={name: array(values.tolist(), dtype="double") for name, values in build_input_bode(signal).items()},
            index=Index.no_index(),
        ),
    ]
    for dataset in datasets:
        print(write_dataset(dataset, dataset_path(dataset.id), overwrite=True))


if __name__ == "__main__":
    main()
