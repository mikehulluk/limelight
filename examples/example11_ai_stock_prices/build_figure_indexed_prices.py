"""Every company's closes divided by its first, on a log scale."""

from __future__ import annotations

from common import dataset_path
from prices import CHIPS, PLATFORMS

from limelight import mpl_subplots, read_dataset
from limelight.build import step


def main() -> None:
    out = step(__file__)
    package = read_dataset(dataset_path("indexed-prices"))
    fig, ax = mpl_subplots(x_group="trading-days", figsize=(8, 4.5))
    for ticker in CHIPS + PLATFORMS:
        ax.plot(package["date"], package[ticker], label=package.column(ticker).label)
    ax.set_yscale("log")
    ax.set_ylabel("First day = 100")
    ax.set_xlabel("Date")
    ax.legend()
    fig.configure(
        id="indexed-prices",
        title="Growth since the first day",
        caption="Each close divided by the company's first close, times 100, on a log scale.",
    )
    print(fig.write_pfig(out))


if __name__ == "__main__":
    main()
