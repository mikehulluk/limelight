"""The signal, its filters and how the story labels code: what the data and report steps share.

The filters are defined once, here: the data step computes their outputs and
responses from them, and the report step names them in its dropdown and
draws the lines the dropdown shows and hides.
"""

from __future__ import annotations

import io
import keyword
import tokenize
from dataclasses import dataclass

import numpy as np

import common  # noqa: F401 - puts Limelight on the path

from limelight import LineArtist, SyntaxStyle, TextControlParameterMatch

SAMPLE_RATE_HZ = 400.0
DURATION_S = 3.0
BODE_MAX_FREQUENCY_HZ = 120.0
COMPONENT_FREQUENCIES_HZ = [2.0, 13.0, 45.0]


@dataclass(frozen=True)
class FilterConfig:
    id: str
    label: str
    family: str
    cutoff_hz: float


FILTERS = [
    FilterConfig("butterworth-8hz", "Butterworth, 2nd order, 8 Hz cutoff", "butterworth", 8.0),
    FilterConfig("butterworth-20hz", "Butterworth, 2nd order, 20 Hz cutoff", "butterworth", 20.0),
    FilterConfig("bessel-8hz", "Bessel, 2nd order, 8 Hz cutoff", "bessel", 8.0),
    FilterConfig("bessel-20hz", "Bessel, 2nd order, 20 Hz cutoff", "bessel", 20.0),
    FilterConfig("critically-damped-20hz", "Critically damped, 2nd order, 20 Hz cutoff", "critical", 20.0),
]


def lowpass_response(config: FilterConfig, frequencies_hz: np.ndarray) -> np.ndarray:
    ratio = frequencies_hz / config.cutoff_hz
    s = 1j * ratio
    if config.family == "butterworth":
        return 1.0 / (s**2 + np.sqrt(2.0) * s + 1.0)
    if config.family == "bessel":
        return 3.0 / (s**2 + 3.0 * s + 3.0)
    if config.family == "critical":
        return 1.0 / (1.0 + s) ** 2
    raise ValueError(f"Unknown filter family {config.family!r}")


# How the story sets the names and words it labels, in its maths and in the
# listing below. The names are LSP's semantic token types; "symbol.x" styles
# the one name x, wherever it is labelled.
SYNTAX = (
    SyntaxStyle("keyword", colour="#cf222e", weight=600),
    SyntaxStyle("function", colour="#8250df"),
    SyntaxStyle("parameter", colour="#953800", italic=True),
    SyntaxStyle("variable", colour="#24292f"),
    SyntaxStyle("number", colour="#0550ae"),
    SyntaxStyle("string", colour="#0a3069"),
    SyntaxStyle("comment", colour="#6e7781", italic=True),
    SyntaxStyle("symbol.x", colour="#1a7f37"),
)


def python_tokens(source: str) -> list[tuple[int, int, int, str]]:
    """Label a Python listing's tokens with Python's own tokenizer.

    Any lexer serves: Limelight wants only (line, start, length, label), lines
    and columns from 0. A name after ``def`` is a function and a name in its
    parentheses a parameter; other names are variables.
    """

    labelled = []
    previous = ""
    in_signature = False
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        (row, col), (end_row, end_col) = token.start, token.end
        if row != end_row:
            continue
        label = None
        if token.type == tokenize.NAME:
            if keyword.iskeyword(token.string):
                label = "keyword"
            elif previous == "def":
                label, in_signature = "function", True
            elif in_signature and previous in ("(", ","):
                label = "parameter"
            else:
                label = "variable"
        elif token.type == tokenize.NUMBER:
            label = "number"
        elif token.type == tokenize.STRING:
            label = "string"
        elif token.type == tokenize.COMMENT:
            label = "comment"
        elif token.string == ")":
            in_signature = False
        if label:
            labelled.append((row - 1, col, end_col - col, label))
        if token.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
            previous = token.string
    return labelled


def build_signal(
    sample_rate_hz: float = SAMPLE_RATE_HZ,
    duration_s: float = DURATION_S,
) -> dict[str, np.ndarray]:
    sample_count = int(sample_rate_hz * duration_s)
    time = np.arange(sample_count) / sample_rate_hz
    low_hz, mid_hz, high_hz = COMPONENT_FREQUENCIES_HZ
    low = 1.0 * np.sin(2.0 * np.pi * low_hz * time)
    mid = 0.55 * np.sin(2.0 * np.pi * mid_hz * time + 0.35)
    high = 0.28 * np.sin(2.0 * np.pi * high_hz * time + 0.8)
    signal = low + mid + high

    columns: dict[str, np.ndarray] = {
        "time": time,
        "low-component": low,
        "mid-component": mid,
        "high-component": high,
        "input-signal": signal,
    }
    fft_frequencies = np.fft.rfftfreq(sample_count, d=1.0 / sample_rate_hz)
    signal_spectrum = np.fft.rfft(signal)
    for config in FILTERS:
        response = lowpass_response(config, fft_frequencies)
        columns[f"output-{config.id}"] = np.fft.irfft(signal_spectrum * response, n=sample_count)
    return columns


def build_input_bode(signal: dict[str, np.ndarray], sample_rate_hz: float = SAMPLE_RATE_HZ) -> dict[str, np.ndarray]:
    samples = signal["input-signal"]
    spectrum = np.fft.rfft(samples)
    frequencies_hz = np.fft.rfftfreq(len(samples), d=1.0 / sample_rate_hz)

    single_sided_amplitude = 2.0 * np.abs(spectrum) / len(samples)
    single_sided_amplitude[0] = np.abs(spectrum[0]) / len(samples)
    frequency_mask = (frequencies_hz > 0.0) & (frequencies_hz <= BODE_MAX_FREQUENCY_HZ)

    bin_frequency_hz = frequencies_hz[frequency_mask]
    bin_spectrum = spectrum[frequency_mask]
    bin_amplitude = np.maximum(single_sided_amplitude[frequency_mask], 1e-12)
    return {
        "frequency-hz": bin_frequency_hz,
        "magnitude-db": 20.0 * np.log10(bin_amplitude),
        "phase-deg": np.angle(bin_spectrum) * 180.0 / np.pi,
    }


def build_bode() -> dict[str, np.ndarray]:
    frequencies_hz = np.logspace(np.log10(0.5), np.log10(BODE_MAX_FREQUENCY_HZ), 650)
    columns: dict[str, np.ndarray] = {
        "frequency-hz": frequencies_hz,
    }
    for config in FILTERS:
        response = lowpass_response(config, frequencies_hz)
        magnitude = np.maximum(np.abs(response), 1e-12)
        columns[f"magnitude-db-{config.id}"] = 20.0 * np.log10(magnitude)
        columns[f"phase-deg-{config.id}"] = np.unwrap(np.angle(response)) * 180.0 / np.pi
    return columns


def visible_for(config: FilterConfig) -> TextControlParameterMatch:
    return TextControlParameterMatch(control_parameter="filter-design", value=config.id)


def filtered_lines() -> list[LineArtist]:
    lines = [
        LineArtist("input-signal", label="Input signal", id="input-reference-line", alpha=0.3),
    ]
    for config in FILTERS:
        lines.append(
            LineArtist(
                f"output-{config.id}",
                label=config.label,
                id=f"output-{config.id}-line",
                visible_when=visible_for(config),
            )
        )
    return lines


def bode_lines(prefix: str, label_suffix: str) -> list[LineArtist]:
    return [
        LineArtist(
            f"{prefix}-{config.id}",
            label=f"{config.label} ({label_suffix})",
            id=f"{prefix}-{config.id}-line",
            visible_when=visible_for(config),
        )
        for config in FILTERS
    ]
