"""Figure: the composite signal and its three sinusoidal components.

Its slider sets the control parameter `reference-line-alpha`, declared in
signals.py; the figure package carries it into the report.
"""

from __future__ import annotations

from common import dataset_package, figure_package, run_here
from signals import REFERENCE_LINE_ALPHA

from limelight import FormSpec, SliderCtrlSpec, mpl_subplots, read_dataset_package


def main() -> None:
    run_here()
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
                controls=[
                    SliderCtrlSpec(
                        id="reference-line-alpha-control",
                        control_parameter=REFERENCE_LINE_ALPHA.id,
                        label="Reference line opacity",
                    )
                ]
            )
        ],
        control_parameters=[REFERENCE_LINE_ALPHA],
    )
    print(fig.write_pfig(figure_package("signal-components"), overwrite=True))


if __name__ == "__main__":
    main()
