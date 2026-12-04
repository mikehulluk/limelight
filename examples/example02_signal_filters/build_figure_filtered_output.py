"""Figure: the composite signal, and the output of the filter the dropdown picks."""

from __future__ import annotations

from common import dataset_package, figure_package
from signals import FILTER, FILTER_FORM, FILTERS

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    signal = read_dataset_package(dataset_package("composite-signal"))
    time = signal["time"]
    fig, ax = mpl_subplots(share_x="signal-time")
    ax.plot(time, signal["input-signal"], label="Input signal", alpha=0.3)
    for config in FILTERS:
        ax.plot(time, signal[f"output-{config.id}"], label=config.label, visible_when=FILTER.when(config.id))
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Amplitude")
    ax.legend()
    fig.configure(
        id="filtered-output",
        title="Selected low-pass output",
        caption="Use the dropdown to compare the selected filter output against the unfiltered signal.",
        forms=[FILTER_FORM],
    )
    print(fig.write_pfig(figure_package("filtered-output"), overwrite=True))


if __name__ == "__main__":
    main()
