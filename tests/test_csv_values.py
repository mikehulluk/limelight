"""A CSV dataset's doubles are written by seriessource and read back exactly
as they were given."""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path

from limelight import csv_dataset
from limelight.datasets import files_of
from limelight.writer import array

AWKWARD = [0.1, 1.0 / 3.0, 1234567890.123456789, 1.6e9 + 0.000123, 2.0**-1074, 1e300, -0.0, 5e-324, 123456789012345.67]


def _dataset(values: list[float]):
    return csv_dataset(id="d", arrays={"x": array(values, dtype="double")})


def _texts(values: list[float]) -> list[str]:
    [file] = files_of(_dataset(values).spec)
    rows = list(csv.reader(io.StringIO(Path(file.path).read_text(encoding="utf-8"), newline="")))
    assert rows[0] == ["x"]
    return [row[0] for row in rows[1:]]


def test_doubles_round_trip_exactly() -> None:
    read = _dataset(AWKWARD)["x"]
    for original, text, value in zip(AWKWARD, _texts(AWKWARD), read, strict=True):
        assert float(text) == original
        assert value == original
        assert math.copysign(1.0, float(value)) == math.copysign(1.0, original)


def test_infinities_and_nan_are_values_seriessource_keeps() -> None:
    # Section 7.1: a double is a number, inf, -inf or nan (no value).
    read = _dataset([1.0, math.inf, -math.inf, math.nan])["x"]

    assert read[:3].tolist() == [1.0, math.inf, -math.inf]
    assert math.isnan(read[3])
