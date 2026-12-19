"""Python's values as pfig's model holds them, for whatever builds it: the
writer's builders and capture alike.

- `number`: a number as the format holds it, a whole one as an int, as JSON
  writes it (`120`, not `120.0`), so a document's bytes do not depend on
  whether a script said `120` or `120.0`.
- `axis_range`: the bounds of an axis's limits or decoration: times when they
  are ISO date strings, numbers otherwise; `ordered` puts numbers low to high.
- `panel_axes_id`: the id of a figure's `n`th panel when it names none.
"""

from __future__ import annotations

import builtins
from datetime import date

import pfig

# A time axis's calendar, by the name the writer's builders take it
# (`AxisDataType.time_series(calendar=...)`), as the format's.
CALENDARS = {None: None, "": None, "CalendarDay": "day", "monthOrdinal1970": "month"}


def number(value: float | None) -> float | None:
    """`value` as the format holds a double: a whole one as an int."""
    if value is None:
        return None
    found = builtins.float(value)
    return int(found) if found.is_integer() else found


def moment_text(value: str) -> str:
    """A bound on a time axis as the format writes a time: a day
    ("2024-01-01") is its start in UTC ("2024-01-01T00:00:00Z"), where the
    viewer always drew it; anything else is kept as given."""
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return value
    return f"{day.isoformat()}T00:00:00Z" if len(value) == 10 else value


def axis_range(axis: str, lower: float | str, upper: float | str) -> pfig.Range:
    """The range of bounds on one axis: times when they are ISO date
    strings, numbers otherwise."""
    if isinstance(lower, str) or isinstance(upper, str):
        if not (isinstance(lower, str) and isinstance(upper, str)):
            raise TypeError(f"{axis}-axis bounds must both be dates or both be numbers, got {lower!r} and {upper!r}")
        return pfig.TimeRange(start=moment_text(lower), end=moment_text(upper))
    return pfig.NumberRange(lower=number(lower), upper=number(upper))


def ordered(range_: pfig.Range) -> pfig.Range:
    """Limits as the viewer always drew them, low to high (an axis drawn
    high to low says `inverted`)."""
    if isinstance(range_, pfig.NumberRange) and range_.lower > range_.upper:
        return pfig.NumberRange(lower=range_.upper, upper=range_.lower)
    return range_


def panel_axes_id(figure_id: str, panel: int = 1) -> str:
    """The id a figure's `panel`th panel is given when it names none.

    Panels are numbered from 1, as they are drawn: the first is
    `<figure>-plot` and the rest `<figure>-plot2`, `-plot3` and so on.
    """
    if panel < 1:
        raise ValueError(f"Panel number {panel!r} must be 1 or more")
    return f"{figure_id}-plot{'' if panel == 1 else panel}"


__all__ = ["CALENDARS", "axis_range", "moment_text", "number", "ordered", "panel_axes_id"]
