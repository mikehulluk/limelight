"""The daily closes, chip companies above platform companies, by date."""

from __future__ import annotations

from common import dataset_package, figure_package
from prices import CHIPS, PLATFORMS

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    package = read_dataset_package(dataset_package("share-prices"))
    columns = package.dataset.arrays
    # Whole days on x make a calendar-day axis, shared with the other price figure.
    fig, (chips, platforms) = mpl_subplots(2, 1, sharex=True, share_x="trading-days", figsize=(8, 6))
    for ax, title, tickers in ((chips, "Chip companies", CHIPS), (platforms, "Platform companies", PLATFORMS)):
        for ticker in tickers:
            ax.plot(package["date"], package[ticker], label=columns[ticker].label)
        ax.set_title(title)
        ax.set_ylabel("Close (USD)")
        ax.legend()
    platforms.set_xlabel("Date")
    fig.configure(
        id="share-prices",
        title="Daily closing share prices",
        caption="Daily closes in US dollars, adjusted for stock splits. TSMC is its New York-listed ADR.",
    )
    print(fig.write_pfig(figure_package("share-prices"), overwrite=True))


if __name__ == "__main__":
    main()
