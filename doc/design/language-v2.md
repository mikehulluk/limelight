# Plan: language reference v2

Status: **superseded** by `figures-core.md` (2026-12-19). Its problem, union
alternatives that arrive in JSON without a tag, so that readers tell them
apart by their fields, goes with the figures: a project's figures become
pfig documents, which are tagged. What is
left of the manifest (project, story, typography, fonts, assets, metadata)
is plain data, for which the open question is Dhall or JSON, not a tagged
v2. Kept for its history; nothing here was built.

> **seriessource (2026-12-18).** Datasets are replaced by seriessource
> `RecordingSpec`s: the `Dataset`, `HdfFile`, `Index` and status types planned
> below become the seriessource ones (tagged JSON with `"kind"`, camelCase),
> imported from `seriessource-v1.dhall`. The rest of this plan stands. The
> design is in lightspeed's `doc/seriessource.md`; section 15 lists every
> limelight change and every example's. Being built on lightspeed's
> `seriessource-design` branch; limelight changes at its step 6.

Version 2 of the manifest language makes every union that carries data
arrive in JSON tagged with its alternative, and uses the break that forces
to put right what the v1 reference bent around the lack of tags. A v2 reader
refuses a v1 package with a message saying to rebuild it; there is no
migration of old packages.

## Why

A manifest is Dhall, evaluated to JSON for the readers. The evaluation, both
ours (`dhall_subset`) and `dhall-to-json`, drops a union alternative's name
and keeps only its payload:

```dhall
let Control = < dropdown : { id : Text, controlParameter : Text }
              | slider   : { id : Text, controlParameter : Text } >
in  [ Control.dropdown { id = "a", controlParameter = "region" }
    , Control.slider   { id = "b", controlParameter = "region" } ]
```

```json
[{"id": "a", "controlParameter": "region"}, {"id": "b", "controlParameter": "region"}]
```

So readers tell alternatives apart by which fields are present, about 80
checks across `semantic.py`, `refs.py`, `app.py`, `qt_app.py`,
`largeseries_bridge.py`, `pdf_export.py` and `typography.py`
(`refs.artist_kind`: `transform` means a time series, `baseline` a stem, `x`
a scatter, otherwise a line). And the reference is written to keep that
guessing possible:

- field names carry their alternative's name so no two alternatives share
  one: `irregularTimeCoordArray`, `irregularArrayCoordArray`,
  `integerDefault`/`floatDefault`/`timeDefault`, `widthMm`/`widthShare`;
- fields exist only as markers: `TimeSeriesArtist.transform`, whose type
  `Transform = < identity >` has no other value, and `StemArtist.baseline`,
  required only so that it is always written;
- some alternatives cannot be told apart at all: a dropdown and a slider
  control are the same record, so the app ignores which the manifest says
  and picks the widget from the parameter's type;
- any new field can silently change what a figure is: a line artist that
  gained an optional `x` would be read as a scatter, and `verify` would pass.

## The encoding

One rule, applied by the evaluator to every union value:

- A union whose alternatives all carry nothing is an enumeration, and a
  value of it is its alternative's name as a string, as in v1:
  `"Linear"`, `"stepsPost"`, `"valid"`.
- Any other union's value is an object with `kind`, the alternative's name.
  A record payload's fields sit beside `kind`; any other payload (a number,
  text, a list, another union) is under `value`; an alternative with no
  payload has `kind` alone.

```json
{"kind": "dropdown", "id": "a", "controlParameter": "region"}
{"kind": "mm", "value": 30}
{"kind": "auto"}
```

`kind` is reserved: no record that is a union payload may have a field of
that name, which the type check of the reference itself enforces (a test
walks the reference's union types).

Payloads that are unions are avoided in the reference by giving the
alternative a record (`addData : { artist : PlotArtist }`, not
`addData : PlotArtist`), so `value` holds only plain values.

## The types

Every union that carries data, in v1 JSON and in v2. Alternatives are
camelCase throughout (v1 mixes `Linear`, `AxesActionAddData` and `csv`).

| Union | v1 JSON | v2 JSON |
|---|---|---|
| `Source`, renamed `Dataset` | the record; `yArrays` present means hdf | `{"kind": "csv", ...}`, `{"kind": "hdf", ...}` |
| `Index` | `"noIndex"`, or the record, told apart by `timeStepNom`, `calendarStep`, `intOrigin`, `floatOrigin`, `irregular*CoordArray` | `{"kind": "regularTime", "origin": ..., "stepNom": 1, "stepDenom": 1, "unit": "ms"}`, `{"kind": "irregularArray", "coordArray": "time", "unit": null}`, `{"kind": "none"}` |
| `TimeOrigin` | `"relative"` or the epoch offset | `{"kind": "relative"}`, `{"kind": "absoluteUtc", "gs": 0, "s": ..., "ns": 0}` |
| `PlotArtist` | the record, told apart by `transform`, `baseline`, `x` | `{"kind": "line", ...}`, `"scatter"`, `"timeSeries"`, `"stem"`; `transform` gone, `baseline` optional, a line's `xOverride` is plain `x` |
| `AxesAction` | the payload, told apart by `y`, `arrow`, `xLimit`, ... | `{"kind": "addData", "artist": {...}}`, `{"kind": "setLimits", "axis": "x", "range": {...}}`, `{"kind": "addDecorator", "decorator": {...}}` |
| `AxisLimit`, replaced by `AxisRange` | four alternatives, X or Y times float or UTC, by field names `xStart`, `xLower`, ... | `{"kind": "float", "lower": 0, "upper": 5}`, `{"kind": "utc", "start": "...", "end": "..."}`; which axis is said by whoever holds it |
| `AxesDecorator` | the record, told apart by `arrow`, `xLimit`, `yLimit` | `{"kind": "annotation", ...}`, `"vSpan"` (`xRange`), `"hSpan"` (`yRange`), `"rect"` (`xRange`, `yRange`) |
| `AxisDataType` | the record, told apart by `scale`, `categories`, `calendar` | `{"kind": "continuous", "unit": ..., "scale": "linear"}`, `"discrete"`, `"timeSeries"` |
| `MapAction` | the record, told apart by `longitudeLower`, `longitude`, `path` | `{"kind": "setLimits", ...}`, `"addDatasetScatter"`, `"addGeoJsonLayer"` |
| `FormCtrlSpec`, renamed `FormControl` | identical records; the tag is lost | `{"kind": "dropdown", ...}`, `{"kind": "slider", ...}`, and `verify` checks a dropdown's parameter is discrete and a slider's numeric |
| `ControlParameterDataType` | the record, told apart by `options`, `integerDefault`, ... | `{"kind": "discrete", "options": [...], "default": ...}`, `{"kind": "integer", "default": ..., "min": ..., "max": ...}`, `"float"`, `"time"` |
| `ColumnWidth` | `"auto"`, `{"widthMm": 30}`, `{"widthShare": 2}` | `{"kind": "auto"}`, `{"kind": "mm", "value": 30}`, `{"kind": "share", "value": 2}` |
| `ImageWidth` (a record of value and unit in v1, to survive flattening) | `{"value": 80, "unit": "millimetres"}` | `{"kind": "mm", "value": 80}`, `{"kind": "percent", "value": 60}` |
| `PageWidth`, `PageHeight` | a number, or `"viewport"`/`"continuous"` | `{"kind": "mm", "value": 210}`, `{"kind": "viewport"}`, `{"kind": "continuous"}` |
| `FontSource` | `"builtin"`, `"system"`, or the bundled record | `{"kind": "builtin"}`, `{"kind": "system"}`, `{"kind": "bundled", "faces": [...], "license": "..."}` |
| `HdfFile` (new: where an hdf dataset's file is) | `remote` and `local`, both optional, "not both" in a comment | `{"kind": "bundled", "path": ..., "sha256": ..., "sizeBytes": ...}`, `"remote"` (`url`, ...), `"local"` (`path`, ...) |

`visibleWhen` becomes a union, `{"kind": "equals", "controlParameter": ...,
"value": ...}`, so other conditions (any of several values, a numeric
range, all of several conditions) can be added later without breaking v2.
With tags, adding an alternative is additive; v1 could not do that safely.

The enumerations stay strings. `AxisScale`, `Alignment` and `FontStyle` move
to camelCase (`"linear"`, `"center"`, `"bold"`); the rest are already.

## Other changes made in the same break

From the review of the v1 reference. Each is its own step (see Order).

**Names.**
- `sources : List Source` becomes `datasets : List Dataset`;
  `IndexedTableFromCsv` and `IndexedTableFromHdf5` become `CsvDataset` and
  `HdfDataset`, matching `csv_dataset`/`hdf_dataset` in Python.
- One spelling, American, as matplotlib and CSS have it: `colour` becomes
  `color` (`SyntaxStyle`), `licence` becomes `license` (`FontSource`). Prose
  in comments is unaffected.
- Every reference to a dataset is `Core.DataReference`
  (`TableViewSpec.data` is plain `Text` in v1).
- The figure-module type aliases nobody uses (`AxisId` beside `AxisSpecId`,
  `PlotPoint`/`PlotArrow` re-exported from the view module) go.

**Lengths.** A length is in millimetres unless its field name ends in `Pt`.
Unions of lengths use `mm` (not `millimetres`), as above. The record fields
keep their names (`marginLR`, `blockGap`, `sizePt`), with the convention
stated once at the top of the document module.

**Times.** A time written as text is ISO 8601 with an offset or `Z`, in
every field that holds one: control parameter `time` bounds, `AxisRange`
`utc`, `Project.created`/`updated`, `SourceProvenance.releaseDate`. `verify`
checks it. An index's origin stays an `EpochOffset`, for its precision.

**Integrity.** Files are named by their full SHA-256 everywhere:
`SourceFileFingerprint` (`sha256Prefix8`) is replaced by `sha256` beside the
file's `path`, for datasets, images and font faces. A CSV dataset has one
file, so its `fileFingerprints` list becomes the one `sha256`. `verify`
then really can tell a swapped file, as `FontFace`'s comment claims today.

**Removed.**
- `Transform` and `TimeSeriesArtist.transform`: a marker with one value.
  When a transform exists it comes back as an optional field.
- `frame` on `MapSpec`, `FormSpec` and `TableViewSpec`, which nothing reads.
  It returns when their layout can be authored.
- `IndexedTableFromCsv.header`: the writer's `Dataset.header` defaults to
  true and nothing sets it false, so every CSV has a header row.

**The reference's own files.**
- `limelight-v2.dhall` merges the modules with `/\` instead of `//`, so two
  modules exporting the same name is a type error, not a silent override.
- The comments are put right: the `Typography` comment is reattached to its
  type (the `SyntaxStyle` block sits between them), and the mentions of
  presets, the old `Basis` family, `LimelightRuntime.table_preview` and
  "re-signing semantics" go.

## Evaluating a manifest

`dhall_subset` emits the encoding above. The writer is unchanged in how it
writes unions (`Limelight.PlotArtist.line { ... }`); only the names and
fields above change in what it writes.

A hand-written manifest the subset cannot read is no longer handed to
`dhall-to-json`, which cannot tag unions: its `--unions-strict` refuses
them, and its other modes drop the name. Instead `dhall` normalises it
(`dhall --file project.dhall normalize`), leaving only literals, records,
unions, lists and `Some`/`None`, and the subset evaluates the result.
`LIMELIGHT_DHALL_TO_JSON` becomes `LIMELIGHT_DHALL`, naming the `dhall`
binary. If normal forms turn out to need more than the subset parses, the
fallback is `dhall encode` and a walk of the CBOR, which keeps every tag;
step 0 settles which.

## Versions

- `limelightVersion = "2.0"`. Readers check it, which no reader does today
  though the Manifest's comment lists it as validation step 1: a major other
  than 2 is refused before anything else is read, by the app, `LL verify`,
  `LL pdf` and `open_limelight`, with "this package was made by an older
  Limelight (format 1.x); rebuild it with this one".
- The reference files are renamed `limelight-v2-*.dhall`, and the v1 files
  deleted; the writer imports `limelight-v2.dhall`.
- Figure and dataset packages hold the writer's own spec, not manifest
  JSON, so the encoding does not touch them, but the renamed fields do:
  both `FORMAT_VERSION`s go to 2, and a version 1 package is refused with
  the same advice. A report and the figure packages it adds are then always
  built by the same Limelight.

## Order

Each step is one commit, leaves every test passing, and leaves every
example's PDF identical to a baseline taken before step 1 (text, and pixels
at 40 dpi). Steps 2 to 6 change the reference in place, still named v1, so
each can be checked alone; step 7 makes it v2.

0. **Spike.** Normalise every example's manifest with `dhall` and evaluate
   it with the subset; settle `normalize` or `encode`. Take the baseline.
1. **Tags.** The evaluator tags unions as above. One helper,
   `union_kind(value)`, replaces every field-presence check, module by
   module; `artist_kind`, `axis_data_type_kind`,
   `control_parameter_data_type_kind`, `font_source_kind`,
   `is_axis_limit_payload` and the `_is_*_artist` helpers go. The app is
   also opened on each example (the PDF does not exercise everything the
   app reads: forms, popouts).
2. **Unions reshaped.** `AxisRange`, `AxesAction` payload records,
   `HdfFile`, `visibleWhen`, the dropdown/slider check, camelCase
   alternatives.
3. **Markers and dead fields removed.** `Transform`, required `baseline`,
   `xOverride` to `x`, the prefixed field names, unread `frame`s, `header`.
4. **Names and spelling.** `Dataset`, `datasets`, `color`, `license`,
   `DataReference`, unused aliases.
5. **Times and hashes.** ISO 8601 checked; full SHA-256.
6. **The reference's own files.** `/\`, comments.
7. **v2.** Rename the files, `limelightVersion = "2.0"`, the version check,
   package `FORMAT_VERSION`s, `LIMELIGHT_DHALL`; README, the design docs
   and the CHANGELOG.

## Open questions

- **`largeSeriesChunkSize`** is a reader setting for the large-series cache,
  not part of the document. Drop it from the manifest (the reader chooses),
  or keep it because a chunk size suits each file? Kept unless decided.
- **The tag's name.** `kind` here; `type` reads as naturally but is easy to
  confuse with Dhall's `Type`.
- **`DataType.calendarPeriod`** is accepted by the writer but never
  inferred, and nothing in the examples or tests uses it. Keep it for
  hand-written manifests, or remove it until something does?
