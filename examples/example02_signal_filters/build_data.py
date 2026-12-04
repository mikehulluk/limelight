"""The composite signal, its filtered outputs and both spectra, each written once as a dataset package."""

from __future__ import annotations

from common import dataset_package
from signals import build_bode, build_input_bode, build_signal

from limelight import Index, array, csv_dataset, write_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    signal = build_signal()
    sources = [
        csv_dataset(
            id="composite-signal",
            title="Composite sinusoidal signal",
            arrays={name: array(values.tolist(), dtype="double") for name, values in signal.items()},
            index=Index.regular_time(step_nom=2500, step_denom=1, step_unit="us"),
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
    for source in sources:
        print(write_dataset_package(source, dataset_package(source.id), overwrite=True))


if __name__ == "__main__":
    main()
