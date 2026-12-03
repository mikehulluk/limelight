"""The share prices, read from the CSV fetch_prices.py saved, and the datasets made from them."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date

from limelight import AxisDataType, Index, SourceProvenance, array, csv_source

PRICES_CSV = "raw/ai_stock_prices.csv"
SOURCE_JSON = "raw/source.json"

CHIPS = ["NVDA", "AMD", "AVGO", "TSM"]
PLATFORMS = ["MSFT", "GOOGL", "AMZN", "META"]
# Every price figure shares the trading-day axis.
DATE_AXIS = AxisDataType.time_series(label="Date", calendar="CalendarDay", share_group="trading-days")


@dataclass(frozen=True)
class Prices:
    days: list[date]
    closes: dict[str, list[float]]
    companies: dict[str, str]
    source: dict


def read_prices() -> Prices:
    with open(SOURCE_JSON, encoding="utf-8") as handle:
        source = json.load(handle)
    companies = source["companies"]
    with open(PRICES_CSV, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return Prices(
        days=[date.fromisoformat(row["date"]) for row in rows],
        closes={ticker: [float(row[ticker]) for row in rows] for ticker in companies},
        companies=companies,
        source=source,
    )


def label(prices: Prices, ticker: str) -> str:
    return f"{prices.companies[ticker]} ({ticker})"


def summary(prices: Prices) -> list[dict]:
    """One row per company, best performer first."""
    rows = []
    for ticker, closes in prices.closes.items():
        high = max(range(len(closes)), key=closes.__getitem__)
        rows.append(
            {
                "company": prices.companies[ticker],
                "ticker": ticker,
                "first": closes[0],
                "last": closes[-1],
                "change": 100.0 * (closes[-1] / closes[0] - 1.0),
                "high": closes[high],
                "high-date": prices.days[high],
            }
        )
    rows.sort(key=lambda row: row["change"], reverse=True)
    return rows


def sources(prices: Prices) -> list:
    """The three datasets: the closes, the closes indexed to the first day, and the summary."""
    first, last = prices.days[0], prices.days[-1]
    provenance = SourceProvenance(
        origin=f"Yahoo Finance: {prices.source['field']}",
        release_date=prices.source["fetched"][:10],
        url="https://query1.finance.yahoo.com/v8/finance/chart/",
    )
    calendar_days = [day.toordinal() for day in prices.days]
    common = {
        "date": array(prices.days, dtype="date", label="Date"),
        "calendar-day": array(calendar_days, dtype="natural", label="CalendarDay"),
    }
    index = Index.irregular_index_array(coordinate_array="calendar-day")
    rows = summary(prices)
    return [
        csv_source(
            id="share-prices",
            title="Daily closing share prices",
            arrays={
                **common,
                **{
                    ticker: array(closes, dtype="double", label=label(prices, ticker), unit="USD")
                    for ticker, closes in prices.closes.items()
                },
            },
            index=index,
            provenance=provenance,
        ),
        csv_source(
            id="indexed-prices",
            title="Closing share prices, first day = 100",
            arrays={
                **common,
                **{
                    ticker: array(
                        [round(100.0 * close / closes[0], 4) for close in closes],
                        dtype="double",
                        label=label(prices, ticker),
                        description="The close divided by the first day's close, times 100",
                    )
                    for ticker, closes in prices.closes.items()
                },
            },
            index=index,
        ),
        csv_source(
            id="summary",
            title="Five-year summary",
            arrays={
                "company": array([row["company"] for row in rows], dtype="text", label="Company"),
                "ticker": array([row["ticker"] for row in rows], dtype="text", label="Ticker"),
                "first": array([row["first"] for row in rows], dtype="double", label=f"Close {first:%d %b %Y}", unit="USD"),
                "last": array([row["last"] for row in rows], dtype="double", label=f"Close {last:%d %b %Y}", unit="USD"),
                "change": array([round(row["change"], 2) for row in rows], dtype="double", label="Change", unit="%"),
                "high": array([row["high"] for row in rows], dtype="double", label="Highest close", unit="USD"),
                "high-date": array([row["high-date"] for row in rows], dtype="date", label="On"),
            },
        ),
    ]
