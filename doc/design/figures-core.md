# `limelight.figures`: the format's own core

Status: **proposed**, not built (2026-12-19). The format it holds is
[`pfig-format.md`](pfig-format.md), version 3.

## 1. What it is

`limelight.figures` holds the `.pfig` format and nothing else:

- **the data model**: plain, frozen dataclasses, one per object of the
  format (`FigurePackage`, `Figure`, `Panel`, the axis kinds, `Line`,
  `Scatter`, `Stem`, `TimeSeries`, the decorations, `Range`, `Table`,
  `Map`, `Form`, `Control`, the parameter kinds, `VisibleWhen`, `View`,
  the view actions, `HeldDataset`, `ReferencedDataset`). Field names are
  the format's names in snake_case. No behaviour beyond construction
  checks, no Dhall, no drawing;
- **the codec**: `load(json_value) -> FigurePackage` and
  `dump(FigurePackage) -> json_value`, `loads`/`dumps` for bytes in the
  format's canonical form. `load` applies every structural rule of
  pfig-format.md sections 1 to 12 and refuses with a `FigureFormatError`
  naming the place (`figure.panels[0].artists[2].lineStyle`);
- **the checks against data**: `check(package, recordings)` applies
  section 13, given each dataset's `ss.RecordingSpec`;
- **package read and write**: `read(path) -> OpenedPackage` (the document,
  the held recordings loaded and confined, the scratch folder of an
  extracted zip) and `write(path, package, recordings, preview_png)`, with
  the entries, confinement, determinism and atomic replacement of
  section 2.

```python
from limelight import figures

opened = figures.read("_build/figures/scatter.pfig")      # checks the document and the held datasets
figures.check(opened.package, {**opened.recordings, **shared})   # the referenced ones from the report
figures.write("out.pfig", opened.package, opened.recordings, preview_png=png)
```

It does **not** depend on Qt (PySide6), matplotlib, Typst, Pillow,
lightspeed, the GUI, the story, typography or Dhall. Everything else
depends on it, never the reverse:

```text
                 seriessource            (recordings: specs, files, checks, signing, downloads)
                      ^
               limelight.figures         (format: model, codec, checks, package I/O)
          ^        ^          ^          ^
   mpl_capture  writer/builders  project (Dhall)  renderers: qt_app, panel_render, pdf_export, preview
   (matplotlib)  (Figure, Panel)  reader, bundle    (matplotlib, Qt, Typst)
                                   ^
                                  cli, app, build (scons helpers)
```

A test enforces the boundary: in a fresh interpreter, `import
limelight.figures` leaves none of `matplotlib`, `PySide6`, `typst`, `PIL`,
`lightspeed` and `limelight.writer` in `sys.modules`.

## 2. Its dependencies

- **seriessource: yes.** Datasets are recordings: the core loads
  `.ssrec`s (`ss.load(confine=...)`), takes their identity
  (`spec.identity()`, the `dataSha256`), finds a column's table and type
  for the checks, and bundles a held recording into a zip (`ss.bundle`).
  seriessource owns every data file, local, bundled or remote; the core
  never opens one.
- **lightspeed: no.** It is used today in two places the core would
  inherit: `semantic.py` calls `lightspeed.axis_kind(table)` to tell a
  time x from elapsed time, and `writer.py` calls it once
  (`_x_is_absolute_time`). `axis_kind` is a dozen lines over the table's x
  column (`dtype`, `time_zone`, `unit`), pure seriessource knowledge. It
  should move into seriessource (`ss.Table.axis_kind`, lightspeed
  re-exporting it), so the core and lightspeed agree by construction
  (decision 11). The colour rule is the same: seriessource has it
  (`_HEX_COLOR`, `CSS_COLORS` in `recordings.py`) and should export it, in
  place of matplotlib's `is_color_like` (decision 14).
- **numpy: not directly.** The model holds Python numbers; capture
  converts numpy scalars before building it.
- **The standard library**: `json`, `zipfile`, `dataclasses`, `pathlib`.

## 3. What violates the boundary today

Found with `grep -nE "^\s*(import|from) (matplotlib|PySide6|typst|lightspeed)"`
over `src/limelight/*.py`, and by importing each module in a fresh
interpreter and looking at `sys.modules`.

**Everything imports matplotlib.** `limelight/__init__.py` imports
`mpl_capture` (top-level `matplotlib`, `matplotlib.pyplot`, `lightspeed`),
`figure_package`, `writer` and `typography`, so importing any submodule,
even `limelight.dhall_subset`, loads matplotlib, lightspeed and Pillow.
`limelight.figures` as a subpackage would inherit that. `__init__.py`
must become lazy (PEP 562 `__getattr__`), or the core cannot be imported
alone at all.

The format code itself:

| Module | Imports | Why it matters |
|---|---|---|
| `package_io.py` | `writer` (top), `signing`, `reader`, `dhall_subset` (lazy) | the spec's encoding is "the writer's dataclasses": `allowed_classes()` lists `writer`'s classes by Python name, so the format is the writer |
| `figure_package.py` | `writer` (top), `datasets`, `reader`; lazily `app`, `qt_app` (`_static_figure_view`), `pdf_export`, `typography`, `matplotlib`, `matplotlib.figure`, `matplotlib.backends.backend_agg`, `matplotlib.pyplot` | reading and writing a package sit in one module with preview rendering through the Qt app's figure code |
| `writer.py` (holds today's model) | `lightspeed` (top), `images` (Pillow), `typography`, `story_markdown`, `story_syntax`, `datasets`, `signing`; lazily `figure_package` | the model's classes live with the project writer, the story and fonts, and render themselves as Dhall |
| `semantic.py` (the figure checks) | `lightspeed` (top), `matplotlib.colors.is_color_like` (top), `typography`, `datasets`, `metadata` | validation needs matplotlib to judge a colour, and lightspeed for an axis kind |
| `reader.py` (home of `LimelightError`, `extract_zip`) | `dhall_subset` (top); lazily `semantic`, `datasets` | the base error and zip extraction are in the project reader |
| `datasets.py` | `seriessource` (top); lazily `lightspeed` (`read_table`, `TableData.kind`) | fine for the core's needs (`load_spec`, `save_dataset`), but they live beside the writer API and the reading code |
| `typography.py` | lazily `matplotlib`, `matplotlib.font_manager`, `PySide6.QtGui` | pulled in by `semantic` and `writer` |
| `refs.py` | nothing heavy | its `dataset['column']` grammar and field-presence `artist_kind` exist only because Dhall drops union tags |

Cycles: `writer` → `figure_package` → `writer`, `package_io` → `writer`,
`reader` → `semantic` → `reader` (the lazy imports hide them).

Not violations (they are the layers above): `mpl_capture`,
`panel_render` (matplotlib), `qt_app`, `qt_downloads`, `dbg_server`
(PySide6), `pdf_export` (Typst, matplotlib), `date_axis` (matplotlib),
`mpl_compare`, `app`, `cli`, `gui_cli`.

Two smaller findings while reading:

- **Nothing reads a numeric parameter.** Values of parameters are read
  only by `visibleWhen`, which takes discrete parameters, so a slider
  today moves and changes nothing (decision 7).
- **An annotation's label moves to the arrow's middle when its text
  contains "lag"** (`qt_app._arrow_label_position`): a guess from the
  label's words. Version 3 says it (`labelAt`).

## 4. Where today's code goes

"core" is `limelight.figures`; "stays" means outside the core, in the
module named or where it is.

| Today | Goes to |
|---|---|
| `package_io.encode`, `decode`, `allowed_classes`, `expect` | removed: replaced by `figures.codec.load`/`dump` |
| `package_io.json_bytes`, `check_member_name`, `is_sha256`, `replacing`, `replace_with`, `write_members`, `write_zip`, `MANIFEST`, `SPEC` | core, `figures.package` (`MANIFEST` goes); the project writer and `bundle.py` import them from there |
| `package_io.PackageError` | core, `figures.errors.FigureFormatError` (a `LimelightError`) |
| `package_io.check_no_imports` | stays, for project Dhall only; pfigs hold no Dhall |
| `reader.LimelightError` | a dependency-free `limelight/errors.py`, imported by the core and by `reader` |
| `reader.extract_zip` | core, `figures.package`; `reader` imports it |
| `figure_package.FORMAT`, `FORMAT_VERSION`, `ZIP_SUFFIX`, `FOLDER_SUFFIX`, `PREVIEW`, `package_kind` | core, `figures.package` |
| `figure_package.DatasetReference`, `FigurePackage` | core, `figures.model` (`ReferencedDataset`, `FigurePackage`) |
| `figure_package.read_figure_package`, `_read`, `_held_entries`, `_reference_entries` | core, `figures.package.read` |
| `figure_package._dhall_fragments` | removed |
| `figure_package.write_figure_package` | split: writing the entries is core (`figures.package.write`); making the document from a `CapturingFigure` or a builder `Figure` and drawing its preview stays, in a new `limelight/figure_build.py` |
| `figure_package._used_dataset_ids`, `_references`, `used_control_parameter_ids` | core, `figures.model` (what a document names: datasets, columns, parameters), by walking the model, not every dataclass |
| `figure_package._stable_share_groups`, `_AUTOMATIC_SHARE_GROUP` | stays, in `mpl_capture`: capture names its groups after the figure when it makes them |
| `figure_package._checked_views`, `_as_view` | `figure_build.py`; the rules (ids unique, at least one view) are the codec's |
| `figure_package.render_preview`, `_render_builder_preview`, `_table_preview_figure`, `_preview_size_inches`, `_apply_typography`, `_copy_figure` | stays, `figure_build.py` (matplotlib, and Qt for a builder figure) |
| `figure_package.add_figure_package`, `_check_reference` | stays, project writer (`writer.py`), using `figures.read` and `figures.check` |
| `writer.LineArtist`, `ScatterArtist`, `StemArtist`, `TimeSeriesArtist`, `Panel`, `AxisDataType`, `FigureSize`, `ImageWidth` (its figure use), `Frame`, `FigureSpec`, `FigureView`, `FigureViewAction`, `AxesAction`, `RawFigureViewAction`, `PlotArrow`, `TableViewSpec`, `ColumnFormat`, `ColumnWidth`, `CellStyleRule`, `MapSpec`, `MapAction`, `FormSpec`, `DropdownCtrlSpec`, `SliderCtrlSpec`, `ControlParameter`, `ControlParameterDataType`, `TextOption`, `TextControlParameterMatch` | core, `figures.model`, renamed and reshaped as version 3 says; their `render()` (Dhall) methods leave them, into `limelight/project_dhall.py`, until the project names figure JSON (decision 12) |
| `writer.axes_action_*`, `map_action_*` helpers | stay as builder conveniences in `writer.py`, returning model objects (`Range`, `XSpan`, …); no Dhall strings |
| `writer.panel_axes_id` | removed: panels have their own ids |
| `writer.Figure`, `FigureViewBuilder`, `figure_view_builder`, `carried_control_parameters` | stay (the builder API), building model objects |
| `writer.FigureContext`, `PageGeometry`, `StorySpacing`, fonts, images, metadata, `LimelightProject` | stay |
| `writer.dataset_path`, `write_datasets`, `DATASETS_FOLDER` | `dataset_path` core (`figures.package`); `write_datasets` stays with the project, calling the core's |
| `datasets.load_spec`, `require_checked`, `save_dataset` | core needs them: move to `figures.package` (or a small `limelight/recordings.py` both use); the writer API (`csv_dataset`, `hdf_dataset`, `Dataset`, `read_table`, scratch files) stays in `datasets.py` |
| `semantic.py`, figure parts: `_validate_axes_spec`, `_validate_plot_artist`, `_require_placeable`, `_validate_axis_limit`, `_validate_axes_decorator`, `_validate_rect_decorator`, `_validate_decorator_style`, `_validate_annotation_color`, `_validate_table_view_spec`, `_validate_map_*`, `_validate_control`, `_validate_figure_view`, `_validate_control_parameters`, `_validate_axis_share_groups`, `_validate_figure_size`, `_validate_panel_geometry`, `_VALID_MARKERS`, `_VALID_LINESTYLES` | core: structural rules into `figures.codec`, data rules into `figures.check`; `is_color_like` replaced by seriessource's colour rule, `lightspeed.axis_kind` by seriessource's |
| `semantic.py`, the rest: metadata, story, assets, fonts and typography, `verify_datasets` | stays; it calls `figures.check` for each figure |
| `semantic.axis_limit_shape`, `is_axis_limit_payload`, `axis_data_type_kind`, `control_parameter_data_type_kind`, `refs.artist_kind`, `refs.parse_column_ref` | removed once renderers read the model (tagged kinds, columns by name) |
| `mpl_capture.py` | stays; builds model objects |
| `panel_render.py`, `date_axis.py`, `qt_app.py`, `app.py`, `pdf_export.py`, `story_typst.py`, `mpl_compare.py` | stay; read figures as model objects instead of manifest dicts |
| `bundle.py`, `reader.py`, `dhall_subset.py`, `signing.py`, `language-reference/` | stay (project packages); `reader`/`bundle` use `figures.package` helpers |
| `build.py` (scons helpers), `cli.py`, `gui_cli.py`, `ll.py` | stay |

The core would be about 1,500 lines: today's model is ~900 lines of
`writer.py` (most of it Dhall rendering, which leaves), the figure checks
~450 of `semantic.py`, the package code ~450 of `figure_package.py` and
`package_io.py`.

## 5. Migration, in steps that each leave the tests green

Each step is one commit; `QT_QPA_PLATFORM=offscreen uv run --extra gui
pytest -q` passes after it (847 passed, 1 skipped, on 98ef375), and every
example builds. Steps 4 and 9 change packages on disk; the others change
no bytes.

1. **Lazy `limelight/__init__.py`.** The same public names, resolved on
   first use through `__getattr__`. Add the boundary test (section 1) for
   an empty `limelight/figures/__init__.py`. Nothing else moves.
2. **`limelight/errors.py`** with `LimelightError`; `reader` and the rest
   import it from there.
3. **seriessource exports `axis_kind` and the colour rule** (a commit in
   the lightspeed repo, `seriessource-design`; lightspeed re-exports
   `axis_kind`). `semantic.py` uses them; it no longer imports matplotlib
   or lightspeed. Colours matplotlib accepted and seriessource does not
   (`"C0"`) are refused; capture converts with `matplotlib.colors.to_hex`.
4. **The core's model and codec, new and unused:** `figures/model.py`,
   `figures/codec.py`, `figures/errors.py`. Tests: the five documents of
   `doc/design/pfig-examples/` load and dump back to the same JSON
   (01 to 04), 05 is refused, and a refusal test per rule of
   pfig-format.md (an unknown field at each level, `null`, each enum, each
   cross-reference).
5. **Version 3 on disk.** `figure_package.py` writes and reads one
   `spec.json` through the codec, by a converter between the writer's
   classes and the model (`to_model`, `from_model`, in
   `figure_package.py`). `manifest.json`, `package_io.encode`/`decode`,
   `allowed_classes`, the `check_no_imports` of pfig fragments go. Tests
   pinning version 2 are rewritten; every example's packages rebuild; the
   example PDFs are compared with a baseline taken before this step (text
   identical, pages equal at 40 dpi), as the seriessource move was.
6. **Package I/O into the core**: `figures/package.py` takes the
   entries, member names, zip determinism, `replacing`, `extract_zip`,
   `dataset_path`, `load_spec`/`save_dataset` and the held/referenced
   checks. `figure_package.py` keeps orchestration and the preview;
   rename it `figure_build.py`.
7. **The writer's figure classes become the model**, a family at a time,
   each its own commit: parameters, forms and `visibleWhen`; tables; maps;
   axes and ranges; decorations and view actions; artists and panels;
   `FigureSpec` and `FigureView`. Each removes that family's part of the
   converter and moves its `render()` into `project_dhall.py`.
   `mpl_capture` and the builders make model objects. After the last, the
   converter is gone and `writer.py` no longer defines figure classes.
8. **The figure checks into the core**: `figures/check.py` from
   `semantic.py`, run on the model. `semantic.py` turns each evaluated
   manifest figure into the model (`figures.codec` over a small adapter
   from the manifest's dict shape), then calls the core.
9. **The project names figures by file** (decision 12): `figures =
   ["figures/<id>.json"]` in `project.dhall`, each a version 3 document's
   figure, views and parameters, read by the core; the Dhall figure types
   leave `language-reference/`; `project_dhall.py` loses its figure half.
   `LL bundle` copies the files.
10. **Renderers read the model**: `app.py`, `qt_app.py`, `panel_render.py`,
    `pdf_export.py`, a module or a figure feature at a time, behind an
    adapter from the model to today's dict shape that each commit shrinks;
    `refs.py` and the field-presence helpers go with the adapter.
11. Then, once accepted, the `image` artist (pfig-format.md 15) is added to
    the core first, then capture and the renderers.

Steps 1 to 4 can land now and change nothing a user sees. Step 5 is the
format change. Steps 9 and 10 are the largest and can wait.

## 6. A separate repo or package?

**Confirmed: not in the lightspeed repo; keep it in limelight as
`limelight.figures` until a second user exists.** The evidence:

- **No second user.** Nothing outside limelight reads or writes a `.pfig`:
  a search of `~/dev/lightspeed` (lightspeed and seriessource) and
  `~/dev/timeseries.basis` finds limelight named only in a comment
  (`seriessource/recordings.py`, on why ids are safe in a limelight
  reference). lightspeed and seriessource do not import limelight.
- **The direction is wrong for lightspeed.** limelight depends on
  lightspeed and seriessource; lightspeed depends on neither limelight nor
  figures. Put in the lightspeed repo, the format would sit beside a
  library it does not use (the core needs no lightspeed, section 2), and
  every format change would be a commit in a second repo for a format
  only limelight reads. seriessource is in that repo because lightspeed
  and limelight both read recordings; the figure format has no such
  second reader.
- **It is still moving.** Version 3 changes most of the JSON, steps 7 to
  10 reshape it again from the inside, and the image artist is pending. A
  separate distribution now would add version pinning across two packages
  (as `uv.lock` already does for lightspeed and seriessource) for every one
  of those changes.
- **The boundary is what matters, and it can be enforced in place**: a
  subpackage with an import test (section 1) keeps the core free of Qt,
  matplotlib and Typst as surely as a separate distribution would. Moving
  it out later is mechanical once it has no imports from the rest of
  limelight.

Move it out when a second program reads or writes figure packages, or
when installing limelight's base dependencies (today including matplotlib
and lightspeed) is a burden for someone who only needs the format.

## 7. Decisions for the owner

Each with the recommendation first.

1. **One document per package.** `spec.json` holds the version, the
   datasets, the figure, its views and parameters; `manifest.json` goes.
   *Alternative:* keep a small manifest to read without the spec. Nothing
   needs that: the spec is small.
2. **`null` refused.** An optional field is absent or it is a value.
   *Alternative:* seriessource's rule (`null` reads as absent), for one
   rule across both formats; or change seriessource to refuse `null` too.
   Recommendation: refuse here, and make seriessource match.
3. **`$` in display text.** Text is drawn as written: renderers escape `$`
   so matplotlib does not read mathtext (today it does, by accident, and
   the Typst PDF does not). *Alternative:* define a maths syntax for
   labels. Not until someone asks.
4. **No signature over the figure document now.** Data are signed in
   their `.ssrec`s. *Alternative:* a `signatures` list over the SHA-256 of
   `spec.json`'s bytes, as story documents have. Add it when a report needs
   to prove who drew a figure.
5. **Ids scoped to the figure.** Panel ids and share groups are unique
   within a figure; a project keeps figures apart (`<figure>/<panel>`
   where it needs one name). *Alternative:* project-wide ids as today
   (`<figure>-plot`), which makes a package's ids depend on others'.
6. **Fewer ids.** Only the figure, panels, views and parameters have ids;
   artists, axes, tables, maps, forms and controls lose theirs (only error
   messages read them; errors give the path). *Alternative:* keep optional
   ids for hover text and logs.
7. **`visibleWhen` on integer parameters**, so a slider steps through
   artists (example 04). Today no numeric parameter is read by anything.
   *Alternative:* remove sliders and numeric parameters until a reader
   exists (the frame slider of the N-D design is dropped).
8. **Arrows only between continuous axes.** Today an arrow's numbers on a
   time axis are matplotlib's day numbers, an accident of the renderer.
   *Alternative:* give points in each axis's own terms (times as ISO text).
9. **Maps stay in the format, without GeoJSON layers** (which a package
   cannot carry). *Alternative:* drop maps from figure packages; no
   example packages one.
10. **No transposed image** in the planned image artist: columns across,
    rows up. *Alternative:* `transpose: true`, or `horizontal`/`vertical`
    as the N-D draft had.
11. **`axis_kind` moves to seriessource**, so the core needs no lightspeed.
    *Alternative:* the core copies the dozen lines (two copies to keep
    equal), or depends on lightspeed (and its native extension).
12. **The project names figure documents** (`figures/<id>.json`) instead
    of re-rendering figures as Dhall, as datasets became `.ssrec`s ("specs
    are never written in Dhall"). Removes the figure half of the Dhall
    reference, `refs.py` and the field-presence guessing language-v2.md
    was written to fix. *Alternative:* language-v2's tagged Dhall for
    figures; two encodings of one figure to keep equal.
13. **Not a separate repo** (section 6).
14. **seriessource's colour rule** (hex, or the 148 CSS names).
    *Alternative:* hex only.
15. **`line` and `timeSeries` stay two kinds**: one reads a column whole
    (≤ 1,000,000 rows), one draws a pyramid's envelope. *Alternative:* one
    `line` that switches by size; it would draw differently by data size,
    which a reader cannot see in the spec.
