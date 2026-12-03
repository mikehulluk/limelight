"""The predator-prey model: its parameters, its simulations, and the analysis the story's views and numbers come from.

The data step runs the simulations; the figure steps and the report read
them back from their dataset packages and analyse them with `seasons`, so
every window and number in the story comes from the same data the figures
plot.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass


Derivative = Callable[[float, float], tuple[float, float]]

DT = 0.05
ALPHA = 1.1
BETA = 0.4
GAMMA = 0.4
DELTA = 0.1
PREY0 = 10.0
PREDATOR0 = 5.0
NOISY_CARRYING_CAPACITY = 30.0
# The coexistence fixed point, where the pulse experiments start.
CONSTANT_PREY = GAMMA / DELTA
CONSTANT_PREDATOR = ALPHA / BETA
PULSE_TIME = 12.0
PREY_PULSE = 12.0
LARGE_PREY_PULSE = 2.0 * PREY_PULSE


def rk4_step(
    derivative: Derivative,
    prey: float,
    predator: float,
    dt: float,
) -> tuple[float, float]:
    k1x, k1y = derivative(prey, predator)
    k2x, k2y = derivative(prey + 0.5 * dt * k1x, predator + 0.5 * dt * k1y)
    k3x, k3y = derivative(prey + 0.5 * dt * k2x, predator + 0.5 * dt * k2y)
    k4x, k4y = derivative(prey + dt * k3x, predator + dt * k3y)

    next_prey = prey + (dt / 6.0) * (k1x + 2.0 * k2x + 2.0 * k3x + k4x)
    next_predator = predator + (dt / 6.0) * (k1y + 2.0 * k2y + 2.0 * k3y + k4y)
    return next_prey, next_predator


def lotka_volterra(
    *,
    alpha: float,
    beta: float,
    gamma: float,
    delta: float,
    prey0: float,
    predator0: float,
    dt: float,
    steps: int,
) -> tuple[list[float], list[float], list[float]]:
    def derivative(prey: float, predator: float) -> tuple[float, float]:
        d_prey = alpha * prey - beta * prey * predator
        d_predator = delta * prey * predator - gamma * predator
        return d_prey, d_predator

    times = [0.0]
    prey = [prey0]
    predator = [predator0]

    for index in range(steps):
        x = prey[-1]
        y = predator[-1]

        next_prey, next_predator = rk4_step(derivative, x, y, dt)

        times.append((index + 1) * dt)
        prey.append(next_prey)
        predator.append(next_predator)

    return times, prey, predator


def lotka_volterra_with_prey_pulse(
    *,
    alpha: float,
    beta: float,
    gamma: float,
    delta: float,
    prey0: float,
    predator0: float,
    dt: float,
    steps: int,
    pulse_time: float,
    prey_pulse: float,
) -> tuple[list[float], list[float], list[float]]:
    def derivative(prey: float, predator: float) -> tuple[float, float]:
        d_prey = alpha * prey - beta * prey * predator
        d_predator = delta * prey * predator - gamma * predator
        return d_prey, d_predator

    times = [0.0]
    prey = [prey0]
    predator = [predator0]
    pulse_applied = False

    for index in range(steps):
        current_time = times[-1]
        next_time = (index + 1) * dt
        next_prey, next_predator = rk4_step(derivative, prey[-1], predator[-1], dt)

        if not pulse_applied and current_time < pulse_time <= next_time:
            next_prey += prey_pulse
            pulse_applied = True

        times.append(next_time)
        prey.append(next_prey)
        predator.append(next_predator)

    return times, prey, predator


def noisy_density_limited_lotka_volterra(
    *,
    alpha: float,
    beta: float,
    gamma: float,
    delta: float,
    carrying_capacity: float,
    prey0: float,
    predator0: float,
    dt: float,
    steps: int,
    population_noise_sd: float,
    seed: int,
) -> tuple[list[float], list[float], list[float]]:
    rng = random.Random(seed)

    def derivative(prey: float, predator: float) -> tuple[float, float]:
        density_limit = 1.0 - prey / carrying_capacity
        d_prey = alpha * prey * density_limit - beta * prey * predator
        d_predator = delta * prey * predator - gamma * predator
        return d_prey, d_predator

    times = [0.0]
    prey = [prey0]
    predator = [predator0]

    for index in range(steps):
        next_prey, next_predator = rk4_step(derivative, prey[-1], predator[-1], dt)

        next_prey += rng.gauss(0.0, population_noise_sd)
        next_predator += rng.gauss(0.0, population_noise_sd)

        times.append((index + 1) * dt)
        prey.append(max(0.001, next_prey))
        predator.append(max(0.001, next_predator))

    return times, prey, predator


def cyclic_lag(
    leading_time: float,
    following_time: float,
    cycle_duration: float,
) -> float:
    lag = following_time - leading_time
    if lag < 0.0:
        lag += cycle_duration
    return lag


def local_minima(values: list[float]) -> list[int]:
    return [
        index
        for index in range(1, len(values) - 1)
        if values[index - 1] > values[index] <= values[index + 1]
    ]


def extrema_in_window(
    times: list[float],
    values: list[float],
    window: tuple[float, float],
) -> tuple[int, int]:
    lower, upper = window
    indices = [
        index
        for index, time in enumerate(times)
        if lower <= time <= upper
    ]
    if not indices:
        raise ValueError(f"No samples inside window {window!r}")

    minimum_index = min(indices, key=lambda index: values[index])
    maximum_index = max(indices, key=lambda index: values[index])
    return minimum_index, maximum_index


def simulations() -> dict[str, tuple[list[float], list[float], list[float]]]:
    """Every simulation, by the id of the dataset it is written as: (times, prey, predator)."""
    common = dict(alpha=ALPHA, beta=BETA, gamma=GAMMA, delta=DELTA, dt=DT)
    pulse = dict(common, prey0=CONSTANT_PREY, predator0=CONSTANT_PREDATOR, steps=1200, pulse_time=PULSE_TIME)
    return {
        "population-simulation": lotka_volterra(prey0=PREY0, predator0=PREDATOR0, steps=2000, **common),
        "noisy-population-simulation": noisy_density_limited_lotka_volterra(
            carrying_capacity=NOISY_CARRYING_CAPACITY,
            prey0=PREY0,
            predator0=PREDATOR0,
            steps=800,
            population_noise_sd=0.02,
            seed=42,
            **common,
        ),
        "pulse-input-constant-state": lotka_volterra_with_prey_pulse(prey_pulse=PREY_PULSE, **pulse),
        "large-pulse-input-constant-state": lotka_volterra_with_prey_pulse(prey_pulse=LARGE_PREY_PULSE, **pulse),
    }


@dataclass(frozen=True)
class Seasons:
    """The deterministic cycle's seasons (prey minimum to prey minimum) and Season 5's extrema and phase lags."""

    season_4_window: tuple[float, float]
    season_5_window: tuple[float, float]
    season_8_window: tuple[float, float]
    phase_analysis_window: tuple[float, float]
    season_5_cycle_duration: float
    prey_peak_point: tuple[float, float]
    predator_peak_point: tuple[float, float]
    prey_range: tuple[float, float]
    predator_range: tuple[float, float]
    peak_lag: float
    trough_lag: float

    @property
    def peak_lag_angle(self) -> float:
        return 360.0 * self.peak_lag / self.season_5_cycle_duration

    @property
    def trough_lag_angle(self) -> float:
        return 360.0 * self.trough_lag / self.season_5_cycle_duration


def seasons(times: list[float], prey: list[float], predator: list[float]) -> Seasons:
    times, prey, predator = list(map(float, times)), list(map(float, prey)), list(map(float, predator))
    prey_minima = local_minima(prey)
    season_5_start_index = prey_minima[4]
    season_5_end_index = prey_minima[5]
    season_4_window = (times[prey_minima[3]], times[season_5_start_index])
    season_5_window = (times[season_5_start_index], times[season_5_end_index])
    season_8_window = (times[prey_minima[7]], times[prey_minima[8]])
    season_5_cycle_duration = season_5_window[1] - season_5_window[0]
    _, prey_max_index = extrema_in_window(times, prey, season_5_window)
    prey_min_index = season_5_start_index
    predator_min_index, predator_max_index = extrema_in_window(times, predator, season_5_window)
    return Seasons(
        season_4_window=season_4_window,
        season_5_window=season_5_window,
        season_8_window=season_8_window,
        phase_analysis_window=(season_4_window[0], season_8_window[1]),
        season_5_cycle_duration=season_5_cycle_duration,
        prey_peak_point=(times[prey_max_index], prey[prey_max_index]),
        predator_peak_point=(times[predator_max_index], predator[predator_max_index]),
        prey_range=(prey[prey_min_index], prey[prey_max_index]),
        predator_range=(predator[predator_min_index], predator[predator_max_index]),
        peak_lag=cyclic_lag(times[prey_max_index], times[predator_max_index], season_5_cycle_duration),
        trough_lag=cyclic_lag(times[prey_min_index], times[predator_min_index], season_5_cycle_duration),
    )
