# `.pfig` version 3: example documents

Hand-written `spec.json` documents in the proposed form
([`../pfig-format.md`](../pfig-format.md)). They show the interface before
it is built. Each file is what a package's `spec.json` would hold. The
`dataSha256` values are placeholders: there are no recordings behind them.

| File | Shows |
|---|---|
| [`01-time-series.spec.json`](01-time-series.spec.json) | a large recording (referenced, shared by a data step) drawn as a `timeSeries` envelope over a held one's stepped `line`, on two time panels that pan together; a second view zoomed to an hour |
| [`02-phase-plot.spec.json`](02-phase-plot.spec.json) | a phase plot: a `line` and a `scatter` of two columns of one table (`x: "prey"`, `y: "predator"`), neither of them the table's x column, coloured by a third; a labelled point |
| [`03-scatter.spec.json`](03-scatter.spec.json) | a scatter of data that is not over time (salinity against depth), coloured and sized by columns, on a log axis with limits; a table of the same dataset |
| [`04-parameters.spec.json`](04-parameters.spec.json) | a dropdown on a discrete parameter and a slider on an integer one, each choosing artists by `visibleWhen`; a view adding a time span |
| [`05-image-planned.spec.json`](05-image-planned.spec.json) | **planned, not accepted**: the reserved `image` artist (pfig-format.md section 15) and an `inverted` axis. A version 3 reader refuses it (`inverted` and `"kind": "image"` are unknown) until the image artist is accepted |

Files 01 to 04 pass a throwaway structural checker written for this
proposal. 05 passes it only with the planned fields allowed, and is
refused without them, which is the rule: unknown means refused.
