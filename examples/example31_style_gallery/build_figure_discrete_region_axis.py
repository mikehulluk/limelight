"""Figure: mean temperature by region, on a discrete x-axis."""

from __future__ import annotations

from common import dataset_path

from limelight import mpl_subplots, read_dataset
from limelight.build import step


def main() -> None:
    out = step(__file__)
    regions = read_dataset(dataset_path("region-mean-temperature"))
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
    print(fig.write_figo(out))


if __name__ == "__main__":
    main()
