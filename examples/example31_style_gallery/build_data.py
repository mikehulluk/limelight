"""The gallery's four datasets, each written once as a dataset.

The figures plot these packages' columns, so their figure packages refer to
the datasets rather than copying them, and the report adds each dataset once
- the builder figures' steps included.
"""

from __future__ import annotations

import math
import random

from common import REGIONS, dataset_path

import seriessource as ss

from limelight import column, csv_dataset, write_dataset
from limelight.build import run_here



def damped_oscillations():
    rng = random.Random(7)
    sample_count = 220
    time = [index * 0.05 for index in range(sample_count)]
    signals: dict[str, list[float]] = {"time": time}
    for name, decay, frequency_hz, noise_sd in (
        ("fast-decay", 1.4, 1.0, 0.02),
        ("medium-decay", 0.6, 1.0, 0.02),
        ("slow-decay", 0.15, 1.0, 0.02),
    ):
        signals[name] = [
            math.exp(-decay * t) * math.sin(2.0 * math.pi * frequency_hz * t) + rng.gauss(0.0, noise_sd)
            for t in time
        ]
    return csv_dataset(
        id="damped-oscillations",
        title="Damped oscillations",
        columns={name: column(values, dtype="double") for name, values in signals.items()},
        x="time",
    )


def depth_measurements() -> tuple[object, dict[str, list]]:
    rng = random.Random(11)
    point_count = 60
    depth_m = [round(rng.uniform(0.0, 100.0), 2) for _ in range(point_count)]
    temperature_c = [round(22.0 - 0.15 * depth + rng.gauss(0.0, 0.6), 2) for depth in depth_m]
    sample_volume_ml = [round(rng.uniform(5.0, 45.0), 1) for _ in range(point_count)]
    region = [REGIONS[index % len(REGIONS)] for index in range(point_count)]
    source = csv_dataset(
        id="depth-measurements",
        title="Depth measurements",
        columns={
            "depth-m": column(depth_m, dtype="double", label="Depth", unit="m"),
            "temperature-c": column(temperature_c, dtype="double", label="Temperature", unit="C"),
            "sample-volume-ml": column(sample_volume_ml, dtype="double", label="Sample volume", unit="mL"),
            "region": column(region, dtype="category", label="Region"),
        },
    )
    return source, {"region": region, "temperature-c": temperature_c}


def region_mean_temperature(measurements: dict[str, list]):
    totals: dict[str, list[float]] = {region: [] for region in REGIONS}
    for region, temperature in zip(measurements["region"], measurements["temperature-c"]):
        totals[region].append(temperature)
    return csv_dataset(
        id="region-mean-temperature",
        title="Region mean temperature",
        columns={
            "region": column(REGIONS, dtype="category", label="Region"),
            "mean-temperature-c": column(
                [sum(totals[region]) / len(totals[region]) for region in REGIONS],
                dtype="double",
                label="Mean temperature",
                unit="C",
            ),
        },
    )


def monthly_revenue():
    rng = random.Random(3)
    revenue = [round(100.0 + 8.0 * month + rng.gauss(0.0, 4.0), 1) for month in range(12)]
    return csv_dataset(
        id="monthly-revenue",
        title="Monthly revenue",
        columns={"revenue": column(revenue, dtype="double", label="Revenue", unit="USD")},
        x=ss.Column("month", "calendarPeriod", label="Month"),
        step="1 month",
        start="2024-01",
    )


def main() -> None:
    run_here(__file__)
    depth, measurements = depth_measurements()
    for source in (damped_oscillations(), depth, region_mean_temperature(measurements), monthly_revenue()):
        print(write_dataset(source, dataset_path(source.id), overwrite=True))


if __name__ == "__main__":
    main()
