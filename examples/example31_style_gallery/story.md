# Plot Styling Gallery

This example demonstrates the explicit styling controls available on plot artists: `color`,
`marker`, `linestyle`, `colorBy`, and the size legend for `sizeBy`.

## Explicit color and linestyle

Line artists can set an explicit `color` (a named matplotlib color or a hex string) and
`linestyle` (`"-"`, `"--"`, `"-."`, or `":"`). A line with neither falls back to the default
color cycle and a solid line.

@figure(explicit-styling)

## Continuous colorBy

Scatter artists can set `colorBy` to a numeric column. Limelight detects the column is numeric and
maps it through a colormap, adding a colorbar. Combined with `sizeBy`, a size legend is also
shown.

@figure(continuous-color-by)

## Categorical colorBy

When `colorBy` names a text/category column instead, Limelight draws one differently-colored group
per distinct value, each with its own legend entry. The `marker` field selects a non-default
marker shape.

@figure(categorical-color-by)

## Discrete x-axis

A discrete x-axis places one point per named category (in first-appearance order) instead of a
numeric coordinate. The first figure above also shows a titled control panel above its plot.

@figure(discrete-region-axis)

## Discrete y-axis

A discrete y-axis gives each category a row. Its categories can be declared, which fixes the order
of the rows and refuses any other value; otherwise they follow first appearance across the panel's
artists. With `linestyle="none"`, a line artist draws its markers alone, as a raster of events.

@figure(discrete-event-axis)

## Calendar month axis with UTC-time limits

A dataset can use a regular calendar Index (`Index.regular_calendar(unit="month", ...)`) instead
of an explicit x column, converting month-since-epoch offsets into real calendar dates. Combined
with a `timeSeries` axis declaring `calendar="CalendarDay"`, the ticks land on real month
boundaries, and `axes_action_set_x_utc_time_limits`/`axes_action_add_utc_time_window_decorator`
set limits and decorators with plain ISO date strings instead of numeric coordinates. The
`axes_action_add_rect_decorator` box takes its x bounds as dates on this axis and its y bounds
as revenue, and shades the region without changing what the axes show.

@figure(monthly-revenue-over-time)
