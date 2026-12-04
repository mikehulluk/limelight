"""The performance test's generated data and its figures, shared by its build steps."""

from __future__ import annotations

import math

from limelight import CapturingFigure, ControlParameter, DatasetPackage, FormSpec, Index, array, csv_dataset, mpl_subplots


FIGURE_COUNT = 30
POINT_COUNT = 10_000
SCENARIOS = [
    ("baseline", "Baseline"),
    ("shock", "Shock event"),
    ("drift", "Long drift"),
    ("cycle", "Nested cycle"),
]
CHAPTER_SIZE = 6

# The Scenario dropdown every figure shares, declared once: each figure's
# package carries it, and the report gets it from them.
SCENARIO = ControlParameter.discrete(
    id="perf-scenario",
    label="Scenario",
    options=SCENARIOS,
    default=SCENARIOS[0][0],
)
SCENARIO_FORM = FormSpec(controls=[SCENARIO.dropdown(id="perf-scenario-control", label="Scenario")])


def deterministic_jitter(point_index: int, figure_index: int, scenario_index: int) -> float:
    raw = math.sin(
        point_index * 12.9898
        + figure_index * 78.233
        + scenario_index * 37.719
    ) * 43758.5453
    return raw - math.floor(raw) - 0.5


def scenario_offset(
    *,
    x_value: float,
    figure_index: int,
    scenario_index: int,
) -> float:
    normalized_x = x_value / float(POINT_COUNT - 1)
    if scenario_index == 0:
        return 0.0

    if scenario_index == 1:
        center = 0.32 + 0.012 * (figure_index % 9)
        rise = 1.0 / (1.0 + math.exp(-(normalized_x - center) * 85.0))
        fall = 1.0 / (1.0 + math.exp(-(normalized_x - center - 0.12) * 85.0))
        return 1.45 * (rise - fall)

    if scenario_index == 2:
        drift = (normalized_x - 0.5) * (1.4 + 0.025 * figure_index)
        wobble = 0.28 * math.sin(normalized_x * math.tau * (2.0 + figure_index % 4))
        return drift + wobble

    nested_frequency = 1.5 + (figure_index % 6) * 0.4
    return 0.68 * math.sin(normalized_x * math.tau * nested_frequency + normalized_x * normalized_x * 8.0)


def rolling_mean(values: list[float], window: int) -> list[float]:
    prefix = [0.0]
    for value in values:
        prefix.append(prefix[-1] + value)

    smoothed = []
    for index in range(len(values)):
        lower = max(0, index + 1 - window)
        sample_count = index + 1 - lower
        smoothed.append((prefix[index + 1] - prefix[lower]) / sample_count)
    return smoothed


def build_series(figure_index: int) -> dict[str, list[float]]:
    x_values = [float(index) for index in range(POINT_COUNT)]
    point_sizes = [
        7.0 + 9.0 * (0.5 + 0.5 * math.sin(index * 0.007 + figure_index * 0.41))
        for index in range(POINT_COUNT)
    ]
    arrays: dict[str, list[float]] = {
        "sample": x_values,
        "point-size": point_sizes,
    }

    amplitude = 1.0 + figure_index * 0.035
    slow_frequency = 0.0048 + (figure_index % 7) * 0.00055
    fast_frequency = 0.019 + (figure_index % 5) * 0.0017
    phase = figure_index * 0.23

    for scenario_index, (scenario_id, _) in enumerate(SCENARIOS):
        values = []
        for point_index, x_value in enumerate(x_values):
            carrier = amplitude * math.sin(x_value * slow_frequency + phase)
            harmonic = 0.42 * math.cos(x_value * fast_frequency + phase * 0.5)
            modulation = 0.18 * math.sin(x_value * 0.0009 * (figure_index % 8 + 1))
            jitter = 0.055 * deterministic_jitter(point_index, figure_index, scenario_index)
            values.append(
                carrier
                + harmonic
                + modulation
                + scenario_offset(
                    x_value=x_value,
                    figure_index=figure_index,
                    scenario_index=scenario_index,
                )
                + jitter
            )

        arrays[f"value-{scenario_id}"] = values
        arrays[f"rolling-{scenario_id}"] = rolling_mean(values, 75 + (figure_index % 5) * 10)

    return arrays


def dataset_id(figure_number: int) -> str:
    return f"perf-series-{figure_number:02d}"


def figure_id(figure_number: int) -> str:
    return f"performance-figure-{figure_number:02d}"


# The story shows each figure twice, in its chapter and on its own detail
# page, as two views: each placement gets a figure number of its own.
def chapter_view_id(figure_id: str) -> str:
    return f"{figure_id}-chapter"


def detail_view_id(figure_id: str) -> str:
    return f"{figure_id}-detail"


def source(figure_number: int):
    """Figure `figure_number`'s 10,000 generated rows."""
    generated = build_series(figure_number - 1)
    return csv_dataset(
        id=dataset_id(figure_number),
        title=f"Performance series {figure_number:02d}",
        arrays={
            name: array(
                values,
                dtype="double",
                label=name.replace("-", " ").title(),
            )
            for name, values in generated.items()
        },
        index=Index.no_index(),
    )


def draw_figure(figure_number: int, package: DatasetPackage) -> CapturingFigure:
    """Figure `figure_number`, captured from its dataset package: for each scenario
    the raw values, their rolling mean and the values as dots, shown while the
    Scenario dropdown is on that scenario."""

    fig, ax = mpl_subplots(share_x="performance-sample", figsize=(8, 4))
    sample = package["sample"]
    for scenario_id, scenario_label in SCENARIOS:
        shown = SCENARIO.when(scenario_id)
        values = package[f"value-{scenario_id}"]
        ax.plot(sample, values, label=f"{scenario_label} raw", alpha=0.55, visible_when=shown)
        ax.plot(sample, package[f"rolling-{scenario_id}"], label=f"{scenario_label} rolling mean", alpha=0.95, visible_when=shown)
        ax.scatter(sample, values, s=package["point-size"], label=f"{scenario_label} markers", visible_when=shown)
    ax.set_xlabel("Sample")
    ax.set_ylabel(f"Signal {figure_number:02d} (a.u.)")
    ax.legend()
    fig.configure(
        id=figure_id(figure_number),
        title=f"Performance figure {figure_number:02d}",
        caption=(
            f"Fake 10,000-point time-series for performance figure {figure_number:02d}. "
            "The shared Scenario control is intentionally reused by every figure."
        ),
        forms=[SCENARIO_FORM],
    )
    return fig
