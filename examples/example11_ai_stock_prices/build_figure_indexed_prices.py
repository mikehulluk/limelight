"""Every company's closes divided by its first, on a log scale."""

from __future__ import annotations

from common import dataset_path, figure_package
from prices import CHIPS, PLATFORMS

from limelight import mpl_subplots, read_dataset
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    package = read_dataset(dataset_path("indexed-prices"))
    fig, ax = mpl_subplots(share_x="trading-days", figsize=(8, 4.5))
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
    print(fig.write_pfig(figure_package("indexed-prices"), overwrite=True))


if __name__ == "__main__":
    main()
