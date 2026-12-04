"""Figure: mean temperature by region, on a discrete x-axis."""

from __future__ import annotations

from common import dataset_package, figure_package

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    regions = read_dataset_package(dataset_package("region-mean-temperature"))
    fig, ax = mpl_subplots()
    ax.plot(regions["region"], regions["mean-temperature-c"], label="Mean temperature")
    ax.set_xlabel("Region")
    ax.set_ylabel("Mean temperature (C)")
    ax.legend()
    fig.configure(
        id="discrete-region-axis",
        title="Mean temperature by region",
        caption=(
            "A discrete x-axis plots one point per named category, in first-appearance order, "
            "instead of a numeric coordinate."
        ),
    )
    print(fig.write_pfig(figure_package("discrete-region-axis"), overwrite=True))


if __name__ == "__main__":
    main()
