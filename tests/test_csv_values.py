"""A CSV dataset's doubles read back exactly as they were written."""

from __future__ import annotations

import csv
import io
import math

import pytest

from limelight import csv_dataset
from limelight.writer import LimelightProject, array

AWKWARD = [0.1, 1.0 / 3.0, 1234567890.123456789, 1.6e9 + 0.000123, 2.0**-1074, 1e300, -0.0, 5e-324, 123456789012345.67]


def _rows(values: list[float]) -> list[str]:
    project = LimelightProject(title="t", authors=["a"])
    dataset = project.add_dataset(csv_dataset(id="d", arrays={"x": array(values, dtype="double")}))
    rows = list(csv.reader(io.StringIO(dataset.csv_bytes().decode("utf-8"), newline="")))
    assert rows[0] == ["x"]
    return [row[0] for row in rows[1:]]


def test_doubles_round_trip_exactly() -> None:
    texts = _rows(AWKWARD)
    for original, text in zip(AWKWARD, texts, strict=True):
        assert float(text) == original
        assert math.copysign(1.0, float(text)) == math.copysign(1.0, original)


def test_whole_doubles_keep_their_point() -> None:
    assert _rows([1.0, 250.0]) == ["1.0", "250.0"]


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_a_non_finite_double_is_refused(bad: float) -> None:
    with pytest.raises(ValueError, match="non-finite"):
        _rows([1.0, bad])
