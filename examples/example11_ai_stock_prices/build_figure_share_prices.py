"""The daily closes, chip companies above platform companies, on the trading-day axis."""

from __future__ import annotations

from common import dataset_package, figure_package, run_here
from prices import CHIPS, DATE_AXIS, PLATFORMS

from limelight import AxisDataType, LimelightProject, LineArtist, Panel, read_dataset_package


def main() -> None:
    run_here()
    package = read_dataset_package(dataset_package("share-prices"))
    columns = package.dataset.arrays
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    project.add_dataset_package(package.path)

    def price_panel(title: str, tickers: list[str]) -> Panel:
        return Panel(
            title=title,
            lines=[LineArtist(ticker, label=columns[ticker].label) for ticker in tickers],
            data="share-prices",
            x="calendar-day",
            x_axis=DATE_AXIS,
            y_axis=AxisDataType.continuous(label="Close", unit="USD"),
        )

    project.add_figure(
        id="share-prices",
        title="Daily closing share prices",
        caption="Daily closes in US dollars, adjusted for stock splits. TSMC is its New York-listed ADR.",
        panels=[price_panel("Chip companies", CHIPS), price_panel("Platform companies", PLATFORMS)],
    )
    print(project.write_figure_package("share-prices", figure_package("share-prices"), overwrite=True))


if __name__ == "__main__":
    main()
