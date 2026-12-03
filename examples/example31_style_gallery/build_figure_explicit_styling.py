"""Figure: three damped oscillations, in an explicit named colour, an explicit hex colour and the default cycle.

Its form's dropdown sets `highlight-region`, which the package carries to
the report.
"""

from __future__ import annotations

from common import HIGHLIGHT_REGION, dataset_package, figure_package, run_here

from limelight import DropdownCtrlSpec, FormSpec, mpl_subplots, read_dataset_package


def main() -> None:
    run_here()
    oscillations = read_dataset_package(dataset_package("damped-oscillations"))
    time = oscillations["time"]
    fig, ax = mpl_subplots()
    ax.plot(time, oscillations["fast-decay"], color="crimson", linestyle="-", label="Fast decay")
    ax.plot(time, oscillations["medium-decay"], color="#1f77b4", linestyle="--", label="Medium decay")
    ax.plot(time, oscillations["slow-decay"], linestyle=":", label="Slow decay")
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Amplitude")
    ax.legend()
    fig.configure(
        id="explicit-styling",
        title="Explicit color and linestyle",
        caption=(
            "Three damped oscillations with the same frequency but different decay rates, styled "
            "with an explicit named color, an explicit hex color, and the default color cycle."
        ),
        forms=[
            FormSpec(
                controls=[DropdownCtrlSpec(id="highlight-region-control", control_parameter=HIGHLIGHT_REGION.id)],
                title="Controls",
                caption="Not wired to the plot; demonstrates a titled control panel.",
            )
        ],
        control_parameters=[HIGHLIGHT_REGION],
    )
    views = [fig.view(id="explicit-styling")]
    print(fig.write_pfig(figure_package("explicit-styling"), views=views, overwrite=True))


if __name__ == "__main__":
    main()
