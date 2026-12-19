# The `.pfig` format, version 3

Status: **proposed**, not built (2026-12-19). It defines what a figure
package holds as a format in its own right, so that it can be read and
written without limelight's Python classes. Version 2, today's, is
described only in "Changes from today" (section 14); nothing here keeps it
readable. A version 2 package is refused with "rebuild it".

Examples in this form: [`pfig-examples/`](pfig-examples/README.md). The
code that would hold the format: [`figures-core.md`](figures-core.md).

Principle: **it works, or it explodes when it might be wrong.** Anything
the reader does not know (a kind, a field, an enumeration value, a package
entry) is refused with an error naming where it is. Nothing is dropped,
guessed or repaired.

## 1. Rules for every JSON object

These follow seriessource's rules (doc/seriessource.md 4.1), so limelight's
documents and seriessource's read alike.

- **Tagged.** An object that is one of several kinds has `"kind"`. No
  object is recognised by which fields it has. `kind` is never a field of
  anything else.
- **camelCase** field names.
- **Closed.** Every object has exactly the fields this document lists for
  its kind. An unknown field is refused, not ignored, at every level.
- **Optional means absent.** An optional field that is left out takes the
  default given here. `null` is never a value: a field holding `null` is
  refused. (seriessource reads `null` as absent; see decision 2.) A
  writer leaves out every field it did not set, and never writes a default
  it filled in.
- **One JSON type per field.** Where a value may be a number or a time,
  the two are different kinds of object (`range`, section 8.4).
- **Numbers** are finite JSON numbers. "Integer" fields hold JSON integers
  within ±(2^53 − 1). There are no NaN or infinities.
- **Times** are ISO 8601 text with `Z` or an offset
  (`"2026-12-18T09:00:00Z"`), to the nanosecond at most.
- **Ids** match `[A-Za-z0-9][A-Za-z0-9._-]*`, seriessource's id rule, and
  are unique among ids of their own sort in the document.
- **Names of columns** are a recording's column names, as seriessource
  defines them.
- **Colours** follow seriessource's colour rule: `#rrggbb` or `#rrggbbaa`
  (hex digits, either case), or one of the 148 CSS colour names in any case.
  matplotlib's other forms (`"C0"`, `"0.5"`, tuples) are refused. Capture
  writes them as hex.
- **Display text** (titles, labels, captions) is Unicode text drawn as
  written. A newline is a line break. See decision 3 about `$`.
- **Lengths**: `lineWidth`, `edgeWidth` and label offsets are in points
  (1/72 inch); a marker `size` is an area in points squared; a figure width
  is in millimetres or a percentage of the text column; `frame` values are
  fractions of the figure.

## 2. The package

A figure package is one figure, compiled, with the data it holds. It comes
as a **zip** (`.pfig`, self-contained) or a **folder** (`.pfigf`, which may
name data files outside it, as a build's working folder holds them). The
two hold the same entries:

| Entry | Required | Holds |
|---|---|---|
| `spec.json` | yes | the document (section 3), UTF-8 |
| `preview.png` | yes | the figure as the script's renderer drew it, to look at without limelight. Never read by a renderer and never carried into a project |
| `datasets/<id>.ssrec` | one per held dataset | a seriessource recording (section 4) |
| the files those `.ssrec`s name | as named | paths relative to the `.ssrec`, inside the package (a zip) or anywhere checked (a folder) |

Any other entry is refused, as is a held dataset with no `.ssrec`, an
`.ssrec` the document does not list, and a member path that is absolute,
holds `\`, `:`, an empty part, `.` or `..`.

- **Reading.** A zip is never read in place: it is extracted whole into a
  scratch folder and its `.ssrec`s loaded with `confine=True` (no path
  leaves the package). A folder's are loaded where they are with
  `confine="checked"` (a path may leave the folder only for an array with
  block checks).
- **Writing** is deterministic: `spec.json` is the document with keys
  sorted, two-space indent, `ensure_ascii` off, a final newline; zip
  entries are in name order, each dated 1980-01-01 00:00:00 with mode
  0644, HDF5 files (`.h5`, `.hdf5`) stored and every other entry deflated;
  the preview has no `Software` or date metadata. The same figure writes
  the same bytes.
- A package is written beside its target and renamed into place once
  complete; a failed write leaves the target as it was.

## 3. The document

```json
{
  "limelightFigure": 3,
  "kind": "figurePackage",
  "datasets": [...],
  "parameters": [...],
  "figure": {...},
  "views": [...]
}
```

| Field | Type | Required | Rule |
|---|---|---|---|
| `limelightFigure` | integer | yes | the format version, `3`. Any other is refused before anything else is read: "made by another limelight; rebuild it" |
| `kind` | `"figurePackage"` | yes | |
| `datasets` | list of dataset entries (4) | yes, may be empty | each id once |
| `parameters` | list of parameters (11) | yes, may be empty | exactly those the figure uses: one named by no control and no `visibleWhen` is refused, as is a use of one not listed |
| `figure` | figure (5) | yes | |
| `views` | list of views (12) | yes, at least one | |

## 4. Data: datasets

A figure's data are seriessource recordings (`RecordingSpec`, `.ssrec`).
seriessource defines them, reads them, checks their values block by block,
owns their files (local, bundled or remote `url`) and their signatures.
This format adds no data format of its own and never describes a column's
type, unit or file.

```json
{"kind": "held", "id": "readings", "dataSha256": "b2d5…1c27"}
{"kind": "referenced", "id": "rig", "dataSha256": "9f1e…07aa"}
```

| Field | Type | Rule |
|---|---|---|
| `kind` | `"held"` or `"referenced"` | |
| `id` | id | the recording's own `id` |
| `dataSha256` | 64 lowercase hex | seriessource's identity of the recording's values |

- **held**: the package holds the recording, `datasets/<id>.ssrec`. On
  reading, the `.ssrec`'s `id` must be `id` and its `dataSha256` must be
  `dataSha256`, or the package is refused.
- **referenced**: the figure draws a recording a build step shared
  (`read_dataset`) and the package does not hold. Whoever adds the figure
  (a report) must have a recording of that id with that `dataSha256`, or
  adding it is refused ("one of the two is stale"). The columns needed are
  those the figure names (section 13), not listed here.
- **Remote data** is a held recording whose arrays are `url` files
  (seriessource 5.5): the package holds the `.ssrec`, with each file's
  `sha256` and block checks, not the file. Downloading is seriessource's
  (`ss.fetch`); a file not downloaded leaves the figure undrawn with a
  Download action, never drawn from unchecked bytes.
- **Signatures** are the recording's own (`signatures` in the `.ssrec`,
  each with `signedDigest`, the hex of the recording's signing digest,
  seriessource 7.5) and are checked by `LL verify`. The figure document is
  not signed (decision 4).

## 5. The figure

```json
{"id": "populations", "title": "Populations over time", "caption": "…",
 "size": {"width": {"kind": "percent", "value": 80}, "aspect": 0.5},
 "panels": [...], "tables": [], "maps": [], "forms": []}
```

| Field | Type | Default | Rule |
|---|---|---|---|
| `id` | id | required | |
| `title` | text | required | non-empty |
| `caption` | text | none | |
| `size` | `{"width"?, "aspect"?}` | the column's width; aspect from the stacked panels | `width` is `{"kind": "mm", "value": > 0}` or `{"kind": "percent", "value": 0 < v ≤ 100}`; `aspect` (height / width) > 0 |
| `panels` | list of panels (6) | required | |
| `tables` | list of tables (9) | required | |
| `maps` | list of maps (10) | required | |
| `forms` | list of forms (11) | required | |

At least one of `panels`, `tables` and `maps` is non-empty.

## 6. Panels

A panel is one set of axes.

```json
{"id": "plot", "title": "Prey", "height": 2, "legend": true,
 "x": {"kind": "time"}, "y": {"kind": "continuous", "label": "Count"},
 "artists": [...], "decorations": [...]}
```

| Field | Type | Default | Rule |
|---|---|---|---|
| `id` | id | required | unique among the figure's panels; what a view's action names |
| `title`, `caption` | text | none | |
| `x`, `y` | axis (7) | required | |
| `artists` | list of artists (8) | required, may be empty | drawn in list order, the first lowest |
| `decorations` | list of decorations (8.5) | `[]` | drawn after the artists, in list order |
| `legend` | boolean | `true` | true: a legend when any artist has a `label`; false: none |
| `height` | number > 0 | 1 | a stacked panel's height relative to the others'; refused with `frame` |
| `frame` | `{"left", "bottom", "width", "height"}` | stacked | the panel's exact place, fractions of the figure, as matplotlib's `add_axes`; within 0..1, width and height > 0. A framed panel leaves the stack and its margins are the author's |

Panels without a `frame` are stacked top to bottom in list order, their
margins fitted to their labels.

## 7. Axes

```json
{"kind": "continuous", "label": "Pressure", "unit": "kPa", "scale": "log", "limits": {"kind": "number", "lower": 1, "upper": 1000}}
{"kind": "time", "label": "Date", "calendar": "day", "shareGroup": "dates"}
{"kind": "discrete", "label": "Region", "categories": ["North", "South"]}
```

Every axis has:

| Field | Type | Default | Rule |
|---|---|---|---|
| `kind` | `"continuous"`, `"time"`, `"discrete"` | required | |
| `label` | text | none | |
| `shareGroup` | id | see below | axes naming one group pan and zoom together; every axis of a group has the same kind and the same kind-specific fields except `label` and `limits` |
| `limits` | range (8.4) | from the data | the range's kind matches the axis: `number` on continuous, `time` on time; refused on discrete |

An x axis with no `shareGroup` is linked to every other such x axis of the
figure, so a stack of panels reads as one; a y axis with none is linked to
nothing. Groups are the figure's own: a project keeps each figure's groups
apart.

| Kind | Its own fields |
|---|---|
| `continuous` | `unit` (text, default none, shown with the label), `scale` (`"linear"` default, `"log"`: every limit and drawn value > 0) |
| `time` | `calendar`: `"instant"` (default: moments, drawn in UTC), `"day"` (whole days), `"month"` (calendar months) |
| `discrete` | `categories`: non-empty list of distinct text; fixes the order, and a value drawn on the axis that is not one is an error when drawn. Absent: categories in order of first appearance across the panel's artists |

What each kind places: a continuous axis places numbers; a time axis
places moments (a recording's `datetime` x or columns, or a calendar x
with a time zone) and days (a calendar x without one); a discrete axis
places any column's values as text. Elapsed time (a number in a time unit)
is a number: it goes on a continuous axis, whose label says the unit.

Planned with the image artist (section 15): `inverted` (boolean, default
false), an axis drawn from high to low.

## 8. Artists, and how they name their data

### 8.1 Naming data

Every artist names **one dataset** by id, `data`, and **columns of it** by
name: `y`, and as its kind allows `x`, `colorBy`, `sizeBy`. Column names
are unique within a recording, so a column names its table; every column
one artist names must be in **one table** of that dataset, or the package
is refused. There is no panel-wide default dataset or x: each artist says
its own.

**Any column may be x.** An artist's `x` may be any column of the table:
its x column, or any other (a phase plot of predator against prey, a
scatter of pressure against temperature, rows in any order). Left out, x
is the table's **x column** (seriessource 7.2), and in a table with no x
column, the row number from 0. `timeSeries` always draws against the
table's x column.

### 8.2 The kinds

| Kind | Draws | Rows |
|---|---|---|
| `line` | a line through `(x, y)` in row order; markers alone with `lineStyle: "none"` | at most 1,000,000 (the table's), else refused: "draw it with a timeSeries artist" |
| `scatter` | a marker at each `(x, y)`, optionally coloured and sized by columns | at most 1,000,000 |
| `stem` | a vertical line from `baseline` to each `(x, y)`, with a marker | at most 1,000,000 |
| `timeSeries` | a min/max envelope of `y` over the table's x column, at one bucket per pixel, raw samples when zoomed in (drawn by lightspeed) | any number |

A line breaks where a part of the table does not join the one before
(seriessource 7.3). A null or NaN cell is a missing sample.

Fields every artist has:

| Field | Type | Default | Rule |
|---|---|---|---|
| `kind` | as above | required | |
| `data` | dataset id | required | listed in `datasets` |
| `y` | column | required | |
| `label` | text | none | its legend entry; unlabelled artists have none |
| `visibleWhen` | condition (11.3) | always shown | |

### 8.3 Fields of each kind

**line**

| Field | Type | Default | Rule |
|---|---|---|---|
| `x` | column | the table's x column | |
| `color` | colour | the renderer's cycle | |
| `alpha` | 0..1 | 1 | |
| `lineStyle` | `"-"`, `"--"`, `"-."`, `":"`, `"none"` | `"-"` | `"none"` needs a `marker` |
| `lineWidth` | number > 0, points | 1.5 | |
| `drawStyle` | `"straight"`, `"stepsPre"`, `"stepsPost"`, `"stepsMid"` | `"straight"` | how samples join; steps hold a value back to the previous sample, forward to the next, or to halfway |
| `marker` | marker code | none | one of `. , o v ^ < > 1 2 3 4 8 s p P * h H + x X D d \| _` |
| `missingMarker` | `"cross"`, `"none"` | `"cross"` | `cross`: a small red cross at a missing sample's x, at the last good value; `none`: a gap |
| `fill` | `{"color", "alpha"?, "baseline"?}` | no fill | shades between the line and `baseline` (number, default 0); `alpha` 0..1, default 1; follows `drawStyle` |

**scatter**

| Field | Type | Default | Rule |
|---|---|---|---|
| `x` | column | the table's x column | |
| `color` | colour | the renderer's cycle | refused with `colorBy` |
| `colorBy` | column | none | numbers: a continuous colour scale; text or categories: one colour per category |
| `colorbar` | boolean | `true` | only with a numeric `colorBy` |
| `colorLabel` | text | the `colorBy` column's name | only with `colorbar` true |
| `sizeBy` | column | none | numbers, each point's area |
| `size` | number > 0, points² | 24 | refused with `sizeBy` |
| `marker` | marker code | `"o"` | |
| `alpha` | 0..1 | 1 | |
| `edgeColor` | colour | `white` | |
| `edgeWidth` | number ≥ 0, points | 0.45 | |

**stem**

| Field | Type | Default | Rule |
|---|---|---|---|
| `x` | column | the table's x column | |
| `baseline` | number | 0 | |
| `color` | colour | the renderer's cycle | |

**timeSeries**

| Field | Type | Default | Rule |
|---|---|---|---|
| `color` | colour | the renderer's cycle | the envelope's edges, and the line zoomed in |
| `fillColor` | colour | `color` | the band between the edges |
| `fillAlpha` | 0..1 | 1 | |
| `targetBuckets` | integer ≥ 1 | one per pixel column | caps the buckets drawn |
| `missingMarker` | `"cross"`, `"none"` | `"cross"` | applies zoomed in to raw samples |

Which axes an artist may use: `line` and `scatter` may use a discrete x
or y; `stem` a discrete x only; `timeSeries` neither. A column placed on a
continuous or time axis, or used as `sizeBy`, is a number, date or time
column; text goes only on a discrete axis. On a time x axis, a line
without `x`, and every `timeSeries`, needs its table's x column to be
moments or days, not elapsed time or row numbers.

### 8.4 Ranges

```json
{"kind": "number", "lower": 0, "upper": 36.05}
{"kind": "time", "start": "2024-01-01T00:00:00Z", "end": "2024-07-01T00:00:00Z"}
```

`lower ≤ upper`, `start ≤ end`. A range's kind must match the axis it is
on (`number`: continuous; `time`: time). Discrete axes take no ranges.

### 8.5 Decorations

Marks in data coordinates that do not change the axes' limits.

| Kind | Fields | Rule |
|---|---|---|
| `xSpan` | `range` (on x), `label`?, `color`?, `alpha`?, `lineWidth`? | a vertical band; a single dotted line when the bounds are equal. `label` is written beside it, inside the axes |
| `ySpan` | `range` (on y), and the same | the same, horizontal |
| `rect` | `xRange`, `yRange`, `label`?, `color`? (default `#f3d36b`), `alpha`? (default 0.35) | a shaded box; neither range may have equal bounds |
| `arrow` | `start`, `end` (each `[x, y]`, numbers), `label`?, `color`?, `labelAt`? (`"start"` default, `"middle"`), `labelOffset`? (`[dx, dy]` points, default `[8, 8]`) | an arrow; `start` equal to `end` is a labelled point. Only on a panel whose x and y are both continuous |

Span and arrow `color` defaults to `#1f5f73`; `alpha` is 0..1; `lineWidth` > 0.

## 9. Tables

A table shows a dataset's columns as rows of text.

| Field | Type | Default | Rule |
|---|---|---|---|
| `title`, `caption` | text | none | |
| `data` | dataset id | required | |
| `table` | table name | the recording's only table | required when the recording has more than one |
| `columns` | list of columns | every column, in order | distinct, all of `table` |
| `rowLimit` | integer ≥ 1 | 2000 | rows beyond it are left out, with a note saying how many |
| `columnFormats` | list of `{"column", "alignment"?, "format"?, "width"?}` | none | `column` is shown; `alignment` `"left"`, `"center"`, `"right"` (default: right for numbers, else left); `format` a Python format spec (`".2f"`), checked; `width` `{"kind": "auto"}` (default), `{"kind": "mm", "value": > 0}` or `{"kind": "share", "value": > 0}` |
| `headerStyle` | list of `"bold"`, `"italic"` | `[]` | |
| `cellStyles` | list of `{"row"?, "column"?, "styles"}` | `[]` | `row`, `column` integers ≥ 0 into the shown grid (absent: every); `styles` non-empty list of `"bold"`, `"italic"` |

## 10. Maps

A map draws points of a dataset over a longitude/latitude extent.

| Field | Type | Default | Rule |
|---|---|---|---|
| `title`, `caption` | text | none | |
| `limits` | `{"longitudeLower", "longitudeUpper", "latitudeLower", "latitudeUpper"}` | from the points | lower ≤ upper |
| `points` | list of `{"data", "longitude", "latitude", "label"?, "colorBy"?, "sizeBy"?}` | required | columns of one table, as artists' (8.1); longitude, latitude and sizeBy numbers |

GeoJSON layers are not in this format: a package cannot carry their files
yet (refused today too). See decision 9.

## 11. Parameters, forms and `visibleWhen`

### 11.1 Parameters

A parameter is a named value a reader changes with a control.

```json
{"kind": "discrete", "id": "region", "label": "Region",
 "options": [{"value": "north", "label": "North"}, {"value": "south", "label": "South"}], "default": "north"}
{"kind": "integer", "id": "season", "label": "Season", "min": 1, "max": 8, "default": 1}
```

| Kind | Fields | Rule |
|---|---|---|
| `discrete` | `id`, `label`, `options` (list of `{"value", "label"}`), `default` | at least one option; values distinct; `default` one of them |
| `integer` | `id`, `label`, `min`, `max`, `default` (integers) | `min ≤ default ≤ max` |
| `float` | `id`, `label`, `min`, `max`, `default` (numbers) | `min ≤ default ≤ max` |

Every field is required. A project that adds two figures with a parameter
of one id needs the two to be equal, or adding is refused.

### 11.2 Forms

```json
{"title": "Controls", "caption": "…", "controls": [{"kind": "dropdown", "parameter": "region", "label": "Region"}]}
```

| Field | Type | Default | Rule |
|---|---|---|---|
| `title`, `caption` | text | none | |
| `controls` | list of controls | required, at least one | |

A control is `{"kind": "dropdown" | "slider", "parameter": id, "label"?: text}`
(label default: the parameter's). A `dropdown` sets a `discrete`
parameter; a `slider` an `integer` or `float` one. Any other pairing is
refused.

### 11.3 `visibleWhen`

```json
{"parameter": "region", "equals": "north"}
{"parameter": "season", "equals": 3}
```

An artist with `visibleWhen` is drawn only while the parameter has that
value. `parameter` is a `discrete` parameter (`equals` one of its option
values) or an `integer` one (`equals` an integer within its range; see open
decision 7). A `float` parameter is refused: equality of floats is not a
condition. On paper, and in the preview, a parameter has its `default`.

## 12. Views

A view is the figure as a story places it (`@figure(view-id)`), with
actions applied over the figure for that place.

```json
{"id": "seasons-4-8", "actions": [
  {"kind": "setLimits", "panel": "plot", "axis": "x", "range": {"kind": "number", "lower": 36.05, "upper": 89.95}},
  {"kind": "addDecoration", "panel": "plot", "decoration": {"kind": "xSpan", "range": {"kind": "number", "lower": 36.05, "upper": 46.8}, "label": "Season 4"}}]}
```

| Field | Type | Rule |
|---|---|---|
| `id` | id | unique among the package's views |
| `actions` | list of actions | may be empty: the figure as it is |

| Action | Fields | Rule |
|---|---|---|
| `setLimits` | `panel`, `axis` (`"x"`, `"y"`), `range` | `panel` is a panel's id; the range matches that axis (8.4) |
| `addDecoration` | `panel`, `decoration` | as the panel's own decorations (8.5) |

A view is always of this package's figure: it has no figure reference. A
writer given no views writes one, with the figure's id and no actions.

## 13. Checking against the data

When a package is read with its datasets (held ones from the package,
referenced ones from whoever adds it), every rule above that names data is
checked, and the package refused if any fails:

- every `data` is a listed dataset, every column a column of it, the
  columns of one artist, table or map point list in one table;
- row limits (8.2), what each axis may place (7, 8.3), a time x needing
  moments or days;
- `visibleWhen`, controls and parameters (11);
- a numeric `colorBy` for `colorbar`, `sizeBy` a number column;
- each held recording's checks, by seriessource (`spec.verify()` in `LL
  verify`; on every read of a block otherwise).

Values are read lazily, when drawn. A value that does not fit when read
(a category not in an axis's `categories`) is an error shown in the
figure's place, naming the dataset.

## 14. Changes from today (version 2)

Version 2's `spec.json` is `package_io.encode` of the writer's Python
dataclasses: each object `{"type": <Python class name>, "fields": {<Python
attribute names>}}`, tuples `{"tuple": [...]}`, dicts `{"dict": [[k, v], ...]}`,
every unset field written as `null`, and several values Dhall source text.
A real one (example 40's `scatter.pfig`, abridged):

```json
{"figure": {"type": "FigureSpec", "fields": {"id": "scatter", "map_specs": [], "panels": [
  {"type": "Panel", "fields": {"data": "readings", "x": null, "frame": null, "lines": [], "stems": [], "time_series": [],
   "scatters": [{"type": "ScatterArtist", "fields": {"array": "pressure", "x": "temperature", "data": "readings",
      "color": "#2c7fb8", "alpha": 0.5, "size": 6.0, "color_by": null, "...": null}}],
   "x_axis": {"type": "AxisDataType", "fields": {"kind": "continuous", "scale": "Linear", "share_group": "scatter-share-1", "...": null}}}}]}},
 "views": [{"type": "FigureView", "fields": {"id": "scatter-all", "ref": "scatter", "actions": []}}],
 "controlParameters": []}
```

and a view action is `{"type": "AxesAction", "fields": {"expression":
"Limelight.AxesAction.AxesActionSetLimits\n  (Limelight.AxisLimit.AxisLimitXFloat\n    { xLower = 0.0 …"}}`.

| Today | Version 3 |
|---|---|
| `manifest.json` (`format`, `formatVersion: 2`, `figureId`, `datasets`, `datasetReferences` with `columns`, `preview`) beside `spec.json` | one document, `spec.json`, headed `"limelightFigure": 3, "kind": "figurePackage"`; `figureId` is `figure.id`; the preview's name is fixed |
| objects tagged with Python class names, fields with Python attribute names (`color_by`) | `kind` tags where there are kinds, camelCase names, defined here |
| `{"tuple": …}`, `{"dict": …}` wrappers | plain JSON lists and objects |
| unset fields written as `null` | left out; `null` refused |
| Dhall source text in `AxesAction.expression`, `ControlParameterDataType.expression`, `MapAction.expression`, checked for imports | no Dhall anywhere: decorations, limits, view actions and parameters are JSON |
| `datasets` (held) and `datasetReferences` (with `columns`) as two lists | one `datasets` list, `kind` `held` or `referenced`; columns are found from the figure |
| `Panel.lines`, `.scatters`, `.stems`, `.time_series`: one list per kind, drawn in that fixed order | one ordered `artists` list, drawn in its order |
| `Panel.data`, `Panel.x` defaults for the panel's artists (`x` seen as `""`) | each artist's own `data`; `x` absent means the table's x column |
| `array` (the y column) | `y` |
| a line's `x`, rendered as `xOverride`; scatter and stem `x` required | `x` optional on line, scatter and stem, meaning the same everywhere |
| `fill_color`, `fill_alpha`, `fill_baseline` on a line | one `fill` object |
| `linestyle`, `linewidth`, `draw_style` | `lineStyle`, `lineWidth`, `drawStyle` |
| `TimeSeriesArtist.data` required but other artists' optional; `transform: "identity"` | `data` required on all; `transform` gone |
| `StemArtist.baseline` required (a marker for dhall-to-json) | optional, default 0 |
| artist, axis, table, map, form and control `id`s (only error messages read them) | gone; only the figure, panels, views and parameters have ids. Errors name a place by path (`panels[0].artists[2]`) |
| `AxisDataType` with `kind`, `scale: "Linear"`, `calendar: null \| "CalendarDay" \| "monthOrdinal1970"`, `unit` also on discrete axes | `kind` `continuous` / `time` / `discrete`; `scale` `"linear"`/`"log"`; `calendar` `"instant"`/`"day"`/`"month"`; `unit` on continuous only |
| `x_axis`/`y_axis` optional (defaults: continuous, y labelled "Value") | `x`, `y` required |
| axis limits as `set_xlim` actions in `Panel.actions` | `limits` on the axis |
| `AxisLimit` (`AxisLimitXFloat` `xLower`…, `AxisLimitXUtcTime` `xStart`…) | `range`, `number` or `time`; the axis is said by whoever holds it |
| decorators `AxesDecoratorVSpan` / `HSpan` / `Rect` / `Annotation`, `floatingLabel`, `labelOffsetDx`/`Dy` | `xSpan`, `ySpan`, `rect`, `arrow`; `label`; `labelOffset: [dx, dy]` |
| an annotation's label put at the arrow's middle when its text contains "lag" | `labelAt`, said |
| `FigureView.ref` (always the package's figure) and `FigureViewAction {ref, action}` | `ref` gone; each action names its `panel` |
| `controlParameters`; a parameter's `default`, `min`, `max` optional; `time` parameters (which no control can set and nothing reads) | `parameters`; every field required; `time` gone |
| `TextControlParameterMatch {control_parameter, value}`, discrete only | `{"parameter", "equals"}`, discrete or integer |
| `DropdownCtrlSpec` / `SliderCtrlSpec`, identical once rendered (the app picks the widget from the parameter) | `dropdown` / `slider`, each checked against the parameter's kind |
| `frame` on forms, tables and maps (never read) | gone; panels keep it |
| `table_views` (`TableViewSpec`), `map_specs` (`MapSpec`), `forms` (`FormSpec`) | `tables`, `maps`, `forms` |
| table `Alignment` `"Left"`…, `FontStyle` `"Bold"`, `ColumnWidth` `"auto"` / `{"widthMm"}` / `{"widthShare"}` | `"left"`, `"bold"`, `{"kind": "auto" \| "mm" \| "share"}` |
| `ImageWidth {millimetres_value, percent_value}` | `{"kind": "mm" \| "percent", "value"}` |
| any colour matplotlib accepts (`is_color_like`), e.g. `"C0"` | seriessource's rule: hex or CSS name |
| `DocumentSignature` allowed in the spec (never used) | not in the spec |
| entries the manifest does not name are extracted and ignored | any other entry refused |
| version 1 refused | versions 1 and 2 refused |

## 15. Reserved: the `image` artist (planned, not yet accepted)

Status: **planned, not accepted.** A version 3 reader refuses `"kind":
"image"` like any unknown kind until it is accepted; then it is added
without restructuring anything above, as one more artist kind and one more
axis field. It depends on seriessource's planned 2-D arrays: the owner
chose (2026-12-19) a separate, simple `Array2D` over the N-D columns first
drafted in doc/seriessource.md §18. A recording gains `images` beside
`tables`; each image is one 2-D array in one file, with optional
coordinates along each axis. §18 is being rewritten; this section follows
that choice, not §18's current text.

```json
{"kind": "image", "data": "camera", "image": "frame",
 "colormap": "gray", "vmin": 0, "vmax": 4095, "colorbar": true, "colorLabel": "Counts",
 "aspect": "equal", "interpolation": "nearest"}
```

| Field | Type | Default | Rule |
|---|---|---|---|
| `data` | dataset id | required | as every artist |
| `image` | image name | required | one of the recording's `images` (not a column) |
| `label` | text | none | |
| `colormap` | name | `"viridis"` | one of a fixed list every renderer draws the same: `viridis`, `plasma`, `inferno`, `magma`, `cividis`, `gray`, `Greys`, `RdBu`, `coolwarm`, `PuOr`, `BrBG`, `twilight`, each also with `_r` |
| `vmin`, `vmax` | numbers | the finite minimum and maximum of the image | `vmin < vmax` |
| `scale` | `"linear"`, `"log"` | `"linear"` | `log` needs `vmin > 0` |
| `colorbar` | boolean | `true` | |
| `colorLabel` | text | the image's label and unit | |
| `interpolation` | `"nearest"`, `"auto"` | `"nearest"` | `auto`: antialiased when there are more cells than pixels |
| `aspect` | `"auto"`, `"equal"` | `"auto"` | `equal` needs both axes' coordinates in one unit |
| `alpha` | 0..1 | 1 | |
| `missingColor` | colour | transparent | NaN cells, and values ≤ 0 on a log scale |
| `visibleWhen` | condition | always shown | as every artist |

The image's columns run along the panel's x and its rows along y, placed
by the image's coordinates (positions 0..n−1 when it has none). Both panel
axes are continuous; an image on a time or discrete axis is refused until
asked for. With it, every axis gains:

| Field | Type | Default | Rule |
|---|---|---|---|
| `inverted` | boolean | `false` | drawn from high to low (`imshow` puts row 0 at the top) |

Dropped from the N-D draft: `z` (the data is named by `image`), `at` and
`atParameter` (there is no frame slider), and `horizontal`/`vertical` (a
2-D image has one way across and one way up; see decision 10).

## 16. Decisions this depends on

The owner's decisions, numbered as in figures-core.md's "Decisions for
the owner", where each has its recommendation. Those that shape this
format: 1 (one document), 2 (`null`), 3 (`$` in text), 4 (signing), 5
(ids scoped to the figure), 6 (fewer ids), 7 (`visibleWhen` on integers),
8 (arrows on continuous axes only), 9 (maps), 10 (no transposed image), 14
(colours), 15 (line and timeSeries stay two kinds).
