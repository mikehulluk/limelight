"""Shared helpers for parsing `dataset_id['column_name']` refs and telling artists apart.

dhall-to-json flattens union alternatives that carry a record payload directly
into the JSON object (no tag key), and renders a no-argument alternative as a
bare string. Shape-detection here (and in semantic.py/figure_render.py) relies on
that encoding.
"""

from __future__ import annotations

import re
from typing import Any

_REF_PATTERN = re.compile(r"^(.+)\['(.+)'\]$")


def parse_column_ref(ref: str) -> tuple[str, str]:
    match = _REF_PATTERN.match(ref)
    if match is None:
        raise ValueError(f"Malformed column ref {ref!r}; expected table_id['column_name']")
    return match.group(1), match.group(2)


def artist_kind(artist: dict[str, Any]) -> str:
    # `image` is always written, and only an image artist has it.
    if "image" in artist:
        return "image"
    # As is `series`, which only a time series artist has.
    if "series" in artist:
        return "timeSeries"
    if "baseline" in artist:
        return "stem"
    if "x" in artist:
        return "scatter"
    return "line"


# A UTC axis is drawn in matplotlib date numbers: days since 1970-01-01 UTC.
NS_PER_DAY = 86_400 * 1_000_000_000
