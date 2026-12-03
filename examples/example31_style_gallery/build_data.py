"""The gallery's four datasets, each written once as a dataset package.

The figures plot these packages' columns, so their figure packages refer to
the datasets rather than copying them, and the report adds each dataset once
- which is also what the report's own builder figures plot.
"""

from __future__ import annotations

import math
import random

from common import dataset_package, run_here

from limelight import Index, array, csv_source, write_dataset_package

REGIONS = ["North", "South", "East", "West"]
MONTH_2024_ORDINAL = (2024 - 1) * 12  # months since the proleptic-Gregorian epoch, 0-based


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
    return csv_source(
        id="damped-oscillations",
        title="Damped oscillations",
        arrays={name: array(values, dtype="double") for name, values in signals.items()},
        index=Index.irregular_index_array(coordinate_array="time", unit="s"),
    )


def depth_measurements() -> tuple[object, dict[str, list]]:
    rng = random.Random(11)
    point_count = 60
    depth_m = [round(rng.uniform(0.0, 100.0), 2) for _ in range(point_count)]
    temperature_c = [round(22.0 - 0.15 * depth + rng.gauss(0.0, 0.6), 2) for depth in depth_m]
    sample_volume_ml = [round(rng.uniform(5.0, 45.0), 1) for _ in range(point_count)]
    region = [REGIONS[index % len(REGIONS)] for index in range(point_count)]
    source = csv_source(
        id="depth-measurements",
        title="Depth measurements",
        arrays={
            "depth-m": array(depth_m, dtype="double", label="Depth", unit="m"),
            "temperature-c": array(temperature_c, dtype="double", label="Temperature", unit="C"),
            "sample-volume-ml": array(sample_volume_ml, dtype="double", label="Sample volume", unit="mL"),
            "region": array(region, dtype="category", label="Region"),
        },
        index=Index.no_index(),
    )
    return source, {"region": region, "temperature-c": temperature_c}


def region_mean_temperature(measurements: dict[str, list]):
    totals: dict[str, list[float]] = {region: [] for region in REGIONS}
    for region, temperature in zip(measurements["region"], measurements["temperature-c"]):
        totals[region].append(temperature)
    return csv_source(
        id="region-mean-temperature",
        title="Region mean temperature",
        arrays={
            "region": array(REGIONS, dtype="category", label="Region"),
            "mean-temperature-c": array(
                [sum(totals[region]) / len(totals[region]) for region in REGIONS],
                dtype="double",
                label="Mean temperature",
                unit="C",
            ),
        },
        index=Index.no_index(),
    )


def monthly_revenue():
    rng = random.Random(3)
    revenue = [round(100.0 + 8.0 * month + rng.gauss(0.0, 4.0), 1) for month in range(12)]
    return csv_source(
        id="monthly-revenue",
        title="Monthly revenue",
        arrays={"revenue": array(revenue, dtype="double", label="Revenue", unit="USD")},
        index=Index.regular_calendar(
            calendar="prolepticGregorian",
            unit="month",
            start_ordinal=MONTH_2024_ORDINAL,
            step=1,
            render_anchor="periodStart",
        ),
    )


def main() -> None:
    run_here()
    depth, measurements = depth_measurements()
    for source in (damped_oscillations(), depth, region_mean_temperature(measurements), monthly_revenue()):
        print(write_dataset_package(source, dataset_package(source.id), overwrite=True))


if __name__ == "__main__":
    main()
