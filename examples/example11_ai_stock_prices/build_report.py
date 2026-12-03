"""Assemble the report from its dataset packages, its figure packages and its story.

Every number the story quotes is computed here, from the saved prices.
"""

from __future__ import annotations

from common import DATASETS, HERE, dataset_package, figure_package, report_output, run_here
from prices import CHIPS, PLATFORMS, read_prices, summary

from limelight import LimelightProject


def main() -> None:
    run_here()
    prices = read_prices()
    first, last = prices.days[0], prices.days[-1]
    project = LimelightProject(
        title="Share prices of major AI companies",
        subtitle=f"Daily closes, {first:%d %B %Y} to {last:%d %B %Y}",
        description=(
            "Five years of daily closing prices for eight listed companies central to AI: "
            "chip companies and the large platform companies. Data from Yahoo Finance."
        ),
        authors=["Limelight examples"],
        document_version="0.1",
    )
    for dataset_id in DATASETS:
        project.add_dataset_package(dataset_package(dataset_id))
    for figure_id in ("share-prices", "indexed-prices", "summary"):
        project.add_figure_package(figure_package(figure_id))

    rows = summary(prices)
    best, worst = rows[0], rows[-1]
    story = f"""
# Share prices of major AI companies

Daily closing prices for eight listed companies central to AI, over the five
years from {first:%d %B %Y} to {last:%d %B %Y}: {prices.source['trading_days']:,} trading days.
The chip companies are {", ".join(prices.companies[t] for t in CHIPS)}; the platform
companies are {", ".join(prices.companies[t] for t in PLATFORMS)}.

Prices are in US dollars, adjusted for stock splits but not for dividends. TSMC is
its New York-listed ADR. The data is from Yahoo Finance, fetched on
{prices.source['fetched'][:10]}.

## Prices

{project.story_figure("share-prices", id="view-share-prices")}

## Growth

Prices start at very different levels, so [Figure](#view-indexed-prices) puts every
company on the same footing: each close is divided by that company's first close.
On a log scale, the same height means the same percentage change.

{project.story_figure("indexed-prices", id="view-indexed-prices")}

Over the five years {best['company']} changed most, {best['change']:+,.0f}%, and
{worst['company']} least, {worst['change']:+,.0f}%. [Table](#view-summary) has every company.

## Summary

{project.story_figure("summary", id="view-summary")}
"""
    project.set_story_markdown(story, base_dir=HERE)
    print(project.write_archive(report_output(), overwrite=True))


if __name__ == "__main__":
    main()
