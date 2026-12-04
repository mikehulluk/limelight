"""Figure: the composite signal and its three sinusoidal components.

Its slider sets the control parameter `reference-line-alpha`, declared in
signals.py; the figure package carries it into the report.
"""

from __future__ import annotations

from common import dataset_package, figure_package
from signals import REFERENCE_LINE_ALPHA

from limelight import FormSpec, mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    signal = read_dataset_package(dataset_package("composite-signal"))
    time = signal["time"]
    fig, ax = mpl_subplots()
    ax.plot(time, signal["input-signal"], label="Composite signal", alpha=0.9)
    for component, label in (("low-component", "2 Hz component"), ("mid-component", "13 Hz component"), ("high-component", "45 Hz component")):
        ax.plot(time, signal[component], label=label)
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Amplitude")
    ax.legend()
    fig.configure(
        id="signal-components",
        title="Three sinusoidal components",
        caption="The input is the sum of low-, mid-, and high-frequency sinusoids.",
        forms=[
            FormSpec(
                controls=[REFERENCE_LINE_ALPHA.slider(id="reference-line-alpha-control", label="Reference line opacity")]
            )
        ],
    )
    print(fig.write_pfig(figure_package("signal-components"), overwrite=True))


if __name__ == "__main__":
    main()
