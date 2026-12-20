# Changelog

Notable changes to Limelight. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) once past 1.0; before that, minor
versions may break things.

## [Unreleased]

## [0.1.0] - 2026-12-20

### Changed: the figure-package format is figo

The format, its package and its extension are now figo: `import figo` and
`figo.mpl`, the dependency `figo-format[mpl]` (figo on PyPI, where the name figo is reserved), a figure package `.figo` (a zip) or
`.figof` (a folder), headed `"figo": 3` (still version 3), and a figure
script's `CapturingFigure.write_figo`. Packages written under the old name
are refused: rebuild them. Nothing is kept under the old names.
Before 2026-12-20 the format was named pfig (`pfig`, `pfig.mpl`, `.pfig`, `.pfigf`, `"pfig": 3`, `write_pfig`), as older commits say; pfig is taken on PyPI.

### Changed: module layout (old → new)

Modules are named for what they hold. A report script that imports from
`limelight` needs no change.

- `limelight.app` → `limelight.runtime`: it is the Qt-free
  `LimelightRuntime`, not the app. `run_app` and `GUI_MISSING_MESSAGE` →
  `limelight.gui_cli`, which starts the app.
- `limelight.semantic` → `limelight.checks` (`check_package`,
  `check_story`, `check_figures`, `verify_datasets`).
- `limelight.writer` is split by what it holds, and gone: `limelight.project`
  (`LimelightProject`, and the package layout: `dataset_path`,
  `write_datasets`, `STORY_PATH`), `limelight.builders` (`Panel`,
  `Figure`, `FigureContext`, `inferred_x_axis`, `map_files`) and
  `limelight.assets` (the story's images, `ImageAsset`, `ResolvedStory`,
  `resolve_story(markdown, StoryImages(...), figures=, views=, signers=)`;
  `BundledFontFace` and `bundled_font`). `SourceProvenance` →
  `limelight.datasets`. The names `limelight.writer` re-exported
  (`column`, `csv_dataset`, `ViewBuilder`, `vline`, `ControlParameter`,
  ...) are all `from limelight import ...`, as before.
- **One `ImageAsset`**, the manifest's. The writer's own (`id`, `path`,
  `converted`, `entry()`) → `assets.PackagedImage(asset=manifest.ImageAsset,
  source_path, converted)`; `ResolvedStory.assets` → `.images`.
  `LimelightProject.image_assets`, which was always empty, is gone.
- `limelight.qt_app` and `limelight.qt_downloads` → the package
  `limelight.qt`, a module for each part of the app: `qt.app`
  (`run_qt_app`, `prompt_for_package_path`), `qt.window`
  (`LimelightWindow`) and `qt.tabs` (its tabs), `qt.story`,
  `qt.story_text` and `qt.story_figures` (the story view), `qt.figures`,
  `qt.tables`, `qt.packages` (the recent list and `StartupPackageDialog`),
  `qt.downloads` (was `qt_downloads`), `qt.document_info`,
  `qt.update_dialog`, `qt.progress` and `qt.common`. Helpers that one
  module now gives another lost their underscore: `_story_html` →
  `qt.story_text.story_html`, `_populate_table_widget` and
  `_fit_auto_widths` → `qt.tables.populate_table_widget` and
  `fit_auto_widths`, `_typography_page` and `_spacing_page` →
  `qt.document_info.typography_page` and `spacing_page` (with
  `show_document_information(parent, runtime)`), `_parameter_signature` →
  `qt.figures.parameter_signature`.

### Changed: capture and drawing are figo.mpl's (old → new)

Capturing a figure from matplotlib and drawing a figure package moved to
`figo.mpl`, the `mpl` extra of figo (lightspeed repository), so a figure
script needs no limelight to write a `.figo`. There is one copy of each:
limelight's are gone, and limelight imports figo.mpl's.

- **Capture names stay, as figo.mpl's own.** `limelight.mpl_subplots`,
  `mpl_capture`, `CapturingFigure`, `CapturingAxes`, `CapturingDataset` and
  `MplCaptureWarning` are re-exported: `mpl_subplots is figo.mpl.subplots`,
  `mpl_capture is figo.mpl`, `MplCaptureWarning is figo.mpl.CaptureWarning`.
  A report script needs no change; a figure script may import
  `figo.mpl` instead. The module `limelight.mpl_capture` is gone:
  `from limelight.mpl_capture import X` → `from figo.mpl import X`
  (`LARGE_SERIES_POINTS`: `figo.mpl.capturing`).
- **Deleted modules** → their figo.mpl home: `limelight.mpl_capture` →
  `figo.mpl.capturing`; `limelight.panel_render` → `figo.mpl.artists`;
  `limelight.date_axis` → `figo.mpl.dates`. `limelight.figure_render` keeps only what is
  limelight's (`configure_figure_typography`, `static_figure_view`,
  `render_figure_view_png`, which register a document's fonts);
  `render_figure_view`, `HoverPoint`, `format_hover_x` →
  `figo.mpl.drawing`.
- **The runtime is a figo.mpl `Source`.** `LimelightRuntime` subclasses
  `figo.mpl.Source`, which holds the figures and datasets and reads them
  (`table`, `plot_series`, `table_preview`, `dataset`). `PlotSeries`,
  `CategoryAxis`, `CategoryError`, `TablePreview`, `table_view_*`,
  `figure_aspect`, `figure_width_px`, `axis_label`, `axis_scale` →
  `figo.mpl.source` (no longer importable from `limelight.app`).
- **Datasets, views, decorations and control parameters are figo.mpl's**,
  still exported by limelight under the same names: `Dataset`,
  `read_dataset`, `write_dataset`, `column`, `read_table` →
  `figo.mpl.data`; `ControlParameter`, `TextOption`, `ViewBuilder`,
  `vline`, `hline`, `vspan`, `hspan`, `shade`, `arrow` → `figo.mpl.build`.
  `csv_dataset(signers=)` and `hdf_dataset` stay limelight's.
- **Figure text**: `typography.FigureText` (a class) →
  `figo.mpl.FigureText`, made from a document's typography by
  `typography.figure_text(typography, fonts)` (was
  `FigureText.from_typography(...)`).
- **Previews**: `fig.write_figo(path, context=FigureContext(...))` →
  `fig.write_figo(path, preview=FigureContext(...).preview())`, for a
  captured figure and a built `Figure` alike. `FigureContext.preview()`
  gives the `figo.mpl.Preview` (column, dpi, the typography's type, DRAFT).
  With no `preview=`, a built `Figure` is previewed in `FigureContext()`, as
  before; a captured figure in matplotlib's own type, unstamped (figo.mpl
  knows no typography).
- **Errors**: writing a figure package (`write_figo`) raises what figo
  raises (`figo.PackageError`, `figo.DataError`, ...) and a ValueError for
  a figure that does not hang together, no longer `FigurePackageError`
  (which reading a package still raises); `limelight.figure_package.
  write_figure_package` is gone (`figo.mpl.write.write_figo(parts, path)`).
  What drawing or reading a dataset refuses (`read_dataset` of an unchecked
  `.ssrec`, a table or series that cannot be read) is a ValueError, not a
  LimelightError; the app, `LL pdf` and Save to CSV report both.
- **`hdf_dataset` gives a 2-D dataset's status column to `ss.from_hdf5`**,
  which now takes `status={column: (dataset, column)}`; a float status is
  refused in from_hdf5's words ("... holds float64 values; status codes are
  integers").

### Changed: a figure is drawn by its view's id (old → new)

Every renderer takes the id of the view it draws, and looks the view up
itself (`runtime.views`), instead of a figure id and the view's actions,
which each caller dug out of the view. A figure as written (no view) is
drawn by its figure id. Give exactly one of `figure=` and `view=`.

- `figo.mpl.drawing.render_figure_view(source, figure, figure_id,
  figure_view_actions=...)` → `render_figure_view(source, fig, *,
  figure=None, view=None, parameter_values=None, zoom_syncs=None,
  hover_sink=None)`. It no longer draws "No figure selected" for a
  `figure_id` of None: the app's figure panel does. An unknown view
  draws "Unknown view: ...", as an unknown figure draws "Unknown figure:
  ...". `figo.mpl.draw(view=)` takes a view id only, not a `figo.View`.
- `figure_render.static_figure_view(runtime, figure_id, *,
  figure_view_actions, ...)` → `static_figure_view(runtime, *,
  figure=None, view=None, parameter_values, width, height, layout_dpi)`;
  `render_figure_view_png(runtime, figure_id, *, figure_view_actions=(),
  ...)` → `render_figure_view_png(runtime, *, figure=None, view=None,
  ...)`; `pdf_export.render_figure_pdf(runtime, figure_id, output_path,
  *, figure_view_actions=(), ...)` → `render_figure_pdf(runtime,
  output_path, *, figure=None, view=None, ...)`.
- **Control parameters are unchanged**: a view fixes no parameter values.
  `parameter_values=` is still passed beside the view (the story's static
  figures and the PDF pass a copy of `runtime.control_parameter_values`;
  the interactive panels the runtime's own, by default).
- `StoryFigureViewState.actions` is gone: a state's `figure_view_id` is
  what is drawn.
- The app (`limelight.qt`): `InteractiveFigureViewPanel.show_figure(
  figure_id, *, figure_number=, figure_view_actions=)` →
  `show_figure(*, figure=None, view=None)`, the panel keeping `figure_id`
  and `view_id`; `FigureViewWindow(runtime, figure_id, *, figure_number=,
  figure_view_actions=, on_closed=)` → `FigureViewWindow(runtime, *,
  figure=None, view=None, on_closed=)`, its number the view's
  (`apply_story_state` is gone); `StoryFigureViewPanel.set_figure(
  figure_id, *, figure_number=, figure_view_actions=)` →
  `set_view(view_id)`, and its `on_popout_requested` is called with the
  view id. The story's render cache is keyed by (view id, parameter
  values, size, layout dpi), and the pop-out windows by (figure id, view
  id; None for the figure as written), not by (figure id, number): two
  unnumbered views of a figure, or one and the figure as written, no
  longer share one window.

### Changed: one interface (old → new)

- **Figures are figo's model.** `Figure` and `Panel` take figo's classes
  where limelight had its own copy of each:
  - artists: `LineArtist(array="y", linestyle=, linewidth=, fill_color=,
    fill_alpha=, fill_baseline=)` → `figo.Line(data=..., y="y",
    line_style=, line_width=, fill=figo.Fill(color=, alpha=, baseline=))`;
    `ScatterArtist`, `StemArtist`, `TimeSeriesArtist`, `ImageArtist` →
    `figo.Scatter`, `figo.Stem`, `figo.TimeSeries`, `figo.Image` (`array=`
    → `y=`). An artist given `data=None` or no `x` takes its panel's.
  - axes: `AxisDataType.continuous(...)`, `.time_series(calendar=
    "CalendarDay")`, `.discrete(...)` → `figo.ContinuousAxis(...)`,
    `figo.TimeAxis(calendar="day")`, `figo.DiscreteAxis(...)`; scales are
    `"linear"`/`"log"` (were `"Linear"`/`"Log"`, also in
    `CapturingAxes.x_scale`/`y_scale`).
  - `Figure(table_views=[TableViewSpec(...)])` → `Figure(table=figo.Table(
    ...))`, with `ColumnFormat`, `ColumnWidth.mm/share/auto()`,
    `CellStyleRule` → `figo.ColumnFormat`, `figo.Millimetres/Share/Auto`,
    `figo.CellStyle`; styles and alignments are lower case (`"bold"`,
    `"left"`).
  - `Figure(map_specs=[MapSpec(actions=[map_action_add_geojson_layer(...),
    map_action_set_limits(...), map_action_add_dataset_scatter(...)])])` →
    `Figure(map=figo.Map(layers=[figo.GeoJsonLayer(file=<path>)],
    limits=figo.MapLimits(...), points=[figo.MapPoints(...)]))`. The
    layer's `.geojson` is read when the figure is added or written (was
    when the action was made).
  - `FigureSize(width=ImageWidth.percent(60))` → `figo.Size(width=
    figo.Percent(value=60))`; `FormSpec` → `figo.Form`;
    `add_image(display_width=ImageWidth.millimetres(90))` →
    `display_width=figo.Millimetres(value=90)`.
  - `ControlParameter` stays: `parameter.dropdown()`, `.slider()` and
    `.when(value)` make what `figo.Form(controls=[...])` and an artist's
    `visible_when=` take, and bring the parameter with the figure.
    `DropdownCtrlSpec`/`SliderCtrlSpec`/`TextControlParameterMatch` are
    gone: by id, `figo.Dropdown(parameter="id")` and the like.
  - `Panel(actions=[axes_action_set_x_limits(a, b), axes_action_add_*(...)])`
    → `Panel(xlim=(a, b), ylim=..., decorations=[vline(...), shade(...)])`.
    `Figure.line(actions=)` likewise. `Panel` is keyword-only.
  - A figure is checked as it is made: what figo refuses is a
    `ValueError` from `Figure(...)` (was a `LimelightError` from `write`).
- **One way to decorate.** `vline`, `hline`, `vspan`, `hspan`, `shade` and
  `arrow` make figo's decorations for a panel (`Panel(decorations=)`) and,
  as methods, for a view; `axes_action_*`, `AxesAction`, `PlotArrow`,
  `FigureViewAction` and `view.annotate(start=...)` → `view.arrow(start,
  end)`. `linewidth=` → `line_width=`. A view's `panel=` is a panel's
  number, from 1, or its id (`CapturingFigure.view_action` is gone).
- **Views register on their figure.** `fig.view("id")` (was
  `fig.view(id=...)`, returned and passed back) adds the view to `fig`,
  which carries it into its package or report: `fig.write_figo(path,
  views=[...])` → `fig.write_figo(path)`. `FigureViewBuilder(figure_id,
  id=...)` → `ViewBuilder(figure_id, "id")`, added with
  `project.add_view(view)` (was `add_figure_view`); `project.figure_views`
  → `project.views`.
- **One `add_figure`**, for a `Figure` or a `CapturingFigure`
  (`TypeError` for anything else). A captured figure needs
  `fig.configure(id=..., title=...)` first. Adding a figure adds the
  datasets it was drawn from (read with `read_dataset`), as a built one
  always did: a captured one no longer needs them added first. Data that
  differs from the project's is still refused ("stale").
- **Capture names its share groups after the figure** (`<figure>-share-1`,
  ...) in a report too, not only in a figure package.
- **A figure package's preview** is drawn from the figure's document, with
  no project written: `LimelightRuntime.from_parts(...)`;
  `LimelightProject.add_document(document, held, files)` adds a figure's
  document, which `add_figure_package` uses.
- **Build steps.** The SCons steps (`Step`, `Data`, `Scan`, `Report`) are
  limelight's: `import limelight.scons; limelight.scons.generate(env,
  out="#_build")` (were in this repository's `SConstruct`). Every step is
  given its target: `run_here(__file__)` and `output_path(default)` →
  `out = step(__file__)`, which works from the script's folder and returns
  the path to write (a data step's: its datasets' folder; a step's own
  arguments follow, `sys.argv[2:]`).
- **Writers replace what is there.** `project.write(path, overwrite=True)`
  → `project.write(path)`; `write_dataset(..., overwrite=)` and
  `fig.write_figo(..., overwrite=)` likewise. `bundle()` and `LL bundle
  --overwrite` keep theirs: a bundle is a reader's copy, made by hand.
- **One name for a figure.** "Figure spec" is gone from the runtime and
  the viewer: `LimelightRuntime.figure_views_for_spec(id)` →
  `figure_views_of(id)`, `app.figure_spec_label` → `app.figure_label`;
  `LL summary` lists `Figures:` and `Views:` (were `Figure specs:` and
  `Figure views:`).
- **A view's story number is called one.** `figure_view_heading(id,
  index=)` and `figure_view_caption_markup(id, index=)` → `number=`;
  `StoryFigureViewState.index` → `.number`. The renderers
  (`static_figure_view`, `render_figure_view`, `render_figure_view_png`,
  `render_figure_pdf`) no longer take `figure_view_index`, which none of
  them read.
- **JSON as seriessource reads and writes it.** `project.json` is written
  by `ss.write_json` (the same bytes as before) and a code tokens file and
  a GeoJSON layer are read by `ss.read_json`, strictly: a duplicate key or
  a lone surrogate is refused.
- **One way to say each thing.** `PageGeometry.paged(...)` →
  `PageGeometry(...)`; `FigureContext.default()` → `FigureContext()`;
  `mpl_subplots(share_x=, share_y=)` → `mpl_subplots(x_group=,
  y_group=)`, which no longer reads like matplotlib's `sharex`;
  `limelight.StatusCode` → `seriessource.StatusCode`;
  `limelight.summary_statistics` is gone (example 1 has its own).
  `project.add_control_parameter(p)` returns the parameter as the project
  holds it, figo's model, as the other `add_*` methods do (was `p`).
- **One `Font`.** `add_builtin_font`, `add_system_font` and
  `add_bundled_font` return the manifest's `Font` (`limelight.Font` is
  now `limelight.manifest.Font`, its `source` a `BuiltinSource`,
  `SystemSource` or `BundledSource`), and `project.fonts` lists them; the
  writer's copy, with `entry()`, `write_files()` and `package_prefix`, is
  gone.
- Gone: `FigureSpec`, `carried_control_parameters`,
  `LimelightProject.figure_document` (`limelight.writer.figure_document`).

- **Column, not array**, for a dataset's columns:
  `csv_dataset(arrays={...})` → `csv_dataset(columns={...})`;
  `array(values, ...)` → `column(values, ...)`; `hdf_array(...)` →
  `hdf_column(...)`; `hdf_dataset(y_arrays=[...])` →
  `hdf_dataset(columns=[...])`; `ArraySpec` → `CsvColumn`, `HdfArraySpec`
  → `HdfColumn`; `Dataset.arrays` → `Dataset.csv_columns`.
- **One rule for errors** (`limelight.errors`). A bad argument to a builder
  or an `add_*` method is a `ValueError` or `TypeError`, at the call; a bad
  package, project or file, and anything found while writing or reading
  one, is a `LimelightError`.
  - `limelight.reader.LimelightError` → `limelight.errors.LimelightError`
    (`limelight.LimelightError` as before); it is an `Exception`, no
    longer a `RuntimeError`.
  - `ImageConversionError`, `ImageWidthError`, `CrossReferenceError`,
    `PdfExportError`, `SigningError` and `UpdateError` are
    `LimelightError`s (were `Exception` or `RuntimeError`).
  - `project.write` raises `LimelightError` (was `ValueError`) for what
    a reader would refuse: a figure that does not fit its data, a story
    placing a view there is not, an image it cannot package.
  - `ControlParameter` raises `ValueError` (was `LimelightError`);
    `csv_dataset` raises `ValueError` for values seriessource refuses.
  - `metadata.MetadataError` is gone: `ValueError`.
- **seriessource's new interfaces.** limelight follows seriessource's
  keyword-only constructors, `read`, `recording.column`, `data_sha256`,
  `load_template`, `downloads.*` and figo's recordings as a list.
  - `csv_dataset(x=ss.Range(A, B), x_column=ss.Column("t", ...))` →
    `csv_dataset(x=ss.Column("t", ...), step=B, start=A)`; `x=` names a
    column, or is the `ss.Column` of evenly spaced rows. With a duration
    or calendar step (`"1 ms"`, `"1 month"`), `x=` may be left out: the
    column is `time`, or the period (`month`). A bare-number step needs
    its column, as seriessource's writer does.
  - `hdf_dataset` reads a column of a 2-D dataset through `ss.from_hdf5`;
    with `url=` and a local copy, `ss.Url.of_file` gives its digest and
    size.
  - A saved or packaged dataset's copies are named by seriessource's
    `ss.bundle`: `<stem>.h5`, then `<stem>-2.h5` (was `<stem>-0.h5`,
    `<stem>-1.h5` when there were several).
  - `datasets.table_of`, `datasets.table_rows` and
    `datasets.require_checked` are gone: `spec.table_of(*columns)`,
    `table.row_count` and `spec.is_checked` / `spec.require_checked`.
  - `$LIMELIGHT_CACHE_DIR` → `$LIMELIGHT_CACHE_FOLDER`;
    `limelight.cachedir.resolve_cache_dir` →
    `limelight.cachefolder.resolve_cache_folder`.

### Added

- **A cover, contents and table of figures.** `LimelightProject(...,
  front_matter=FrontMatter(cover_page=True, table_of_contents=True,
  table_of_figures=True))` puts them before the story, in the viewer and the
  PDF, where the story's pages then have a footer with the title and page
  number. `cover_label` and `cover_date` add a line above the title and one
  below the authors. See `doc/design/pdf-cover-header-footer.md`.
- **SVG story images.** The viewer shows a PNG Typst draws from the SVG, and
  the PDF places the SVG itself, which ships in the package. An SVG holding
  script, or referring to anything outside itself, is refused. Drawing one
  needs the `gui` extra.
- **The space below a figure, set on its own**:
  `StorySpacing(figure_gap_after_mm=...)`; unset, it is `figure_gap_mm`.

### Changed

- **The manifest is JSON: `project.json`**, specified in
  `doc/design/project-format.md` and designed as figo's and seriessource's
  documents are: headed `"limelight": 1` and `"kind": "project"`,
  camelCase, closed (an unknown field is refused), an optional field left
  out and never `null`, read strictly by `ss.read_json`, and every refusal
  naming its place (`story.typography.body.weight: 950 is not a weight
  between 100 and 900`). The same project writes the same bytes. The
  project's fields (title, authors, ...) are the document's own, a page
  with no width or height is one without the field, and an image's
  `displayWidth` is figo's width. A package holding `project.dhall` is
  refused: rebuild it.
  - The manifest is read once into a typed model, `limelight.manifest`
    (`Manifest`, `Story`, `Font`, `ImageAsset`, `CodeTokens`,
    `MetadataEntry`, `FrontMatter`, with `PageGeometry`, `StorySpacing`
    and `Typography`), which every renderer reads; `manifest.loads` and
    `manifest.dumps` read and write it. `LimelightPackage.manifest()`
    replaces `manifest_json()` and `manifest_bytes()` `manifest_text()`;
    `checked()` returns the model; `LimelightRuntime` and `LimelightWindow`
    take it. `LimelightProject.manifest()` replaces
    `render_project_dhall()`.
  - What the manifest alone says is checked when it is read
    (`manifest.check`); `semantic.check_figures(figures, datasets)`
    replaces `validate_manifest_semantics(manifest, datasets, figures)`.
    `resolve_fonts` and `verify_fonts` take the manifest's `fonts`;
    `typography_from_story`, `text_style_from_manifest`,
    `validate_fonts_and_typography`, `font_source_kind`,
    `PageGeometry.from_manifest` and `StorySpacing.from_manifest` are gone.
  - `LL json` prints the package's `project.json`.
  - `MetadataEntry` and `FrontMatter` are `limelight.manifest`'s (still
    exported by `limelight` and `limelight.writer`).
- **Capture records figo's model.** A `CapturingAxes` records each call as
  figo's artist or decoration (`figo.Line`, `figo.Scatter`, `figo.YSpan`,
  ...) rather than as the writer's builders, and `to_panel(id=...)`
  returns a `figo.Panel`; `recorded_artists(kind)` lists what it recorded,
  replacing its `lines`, `scatters` and `stems` lists (`ax.lines` is
  matplotlib's again). The writer's builders (`LineArtist`, `Panel`,
  `Figure.line`, ...) stay, for figures written without matplotlib.
- **`limelight-setting.json` is read from the user's config folder only**
  (`~/.config/limelight/`, `%APPDATA%\limelight\`), not the current folder or
  home; and one that cannot be used is refused by the app as by `LL` (the
  app used to log it and carry on).
- **One figure model, figo's, end to end.** A project stores each figure
  as its figo document, `figures/<id>.json` in the package, the same
  document as a `.figo`'s `spec.json`: the figure, its views (one named
  after the figure when it has none) and the control parameters it uses,
  referring to the project's datasets by id. The manifest names them
  (`"figures": ["figures/<id>.json", ...]`) and has no figure, view or
  control parameter of its own. A package made by an older Limelight is
  refused: rebuild it. A control parameter no figure uses is not written.
  `LimelightPackage.figures()` reads the documents;
  `semantic.check_figures(figures, datasets)` checks them.
- **The writer's figure classes build figo's model.** Each builder has
  `build()`, giving figo's dataclass; `.render()` is gone from them. What a project holds is figo's model, from the moment it is added:
  - `add_figure(...)` and `add_figure_package(...)` return the
    `figo.Figure` (was the writer's `FigureSpec`); `project.figures` are
    `figo.Figure`s, `project.figure_views` `figo.View`s (no `.ref`) and
    `project.control_parameters` figo's parameters. `add_figure_view`
    returns the `figo.View`.
  - `AxesAction` holds limits (`axis`, `limits`) or a `decoration`, figo's
    model (was manifest text); `MapAction` holds its `model`, `ColumnWidth` its
    `model`. `FigureView`, `geojson_layer_action` and
    `FigureSpec._artist_actions` are gone, and so are `MapSpec.frame` and
    `TableViewSpec.frame`, which were never drawn.
  - A value the format refuses is refused when the project (or a figure
    package) is written, as a `ValueError` naming the figure and the place
    (`figure 'f': figure.panels[0].artists[0].lineWidth: ...`), not when it
    is verified. A dropdown sets a discrete parameter and a slider an
    integer or float one (it was the parameter that chose).
- **One way to make a view: `fig.view(id=...)`,** added with
  `project.add_figure_view(view)`. `fig` is a built or captured figure; for
  a figure added from a package, `FigureViewBuilder(figure_id, id=...)`.
  `figure_view_builder` and `add_figure_view(id=, ref=, actions=)` are
  gone, and `write_figo(views=)` takes views made so.
- **One name for capture's subplots: `limelight.mpl_subplots`**
  (`mpl_capture.subplots` is now `mpl_capture.mpl_subplots`, the same
  function).
- **A captured figure's package preview is drawn by Limelight,** as a
  built figure's is and as the report will show it; it was the script's
  matplotlib figure, restyled. `figure_package.render_preview` is gone.
- **`hdf_dataset` is `ss.from_hdf5`'s spec** with labels, descriptions,
  nullability, a column of a 2-D dataset, a title, provenance, signatures
  and a URL added. Evenly spaced rows are `step=` (with `start=`), as there:
  `step="1 ms"` for `x=ss.Range(0, "1/1000"), x_column=ss.Column("time",
  "double", unit="s")`. Left out, `status_codes` are seriessource's
  valid/invalid.
- **Limelight's cache folder is `limelight` in the user's cache folder**
  (`ss.user_cache_folder()`, beside seriessource's and lightspeed's), unless
  `LIMELIGHT_CACHE_DIR` names one. On Windows it was `Limelight\Cache`.
- **A panel's artists are one ordered list,** drawn in that order:
  `Panel(artists=[...])` (was `lines=`, `scatters=`, `stems=`,
  `time_series=` and `images=`, drawn by kind) and `Figure.line(...,
  artists=[...])` (was `y=`, `scatter=`, `stem=`, `time_series=`). A line
  may still be given as its array's name, or an `(array, label)` pair. A
  captured figure keeps the order the script drew in, and a figure package
  of any order can be added. `Figure.line` no longer takes `map_specs=` or
  `table_views=`: a figure is one thing.
- **A view sets limits and adds decorations, nothing else,** in a project as
  in a figure package: one that adds an artist is refused when its package
  is checked.
- **A line or span drawn without a width is 1.5 points,** figo's default
  (a line was 2, a span's marker line 1.7).
- **`add_figure_package` refuses with one error,** `FigurePackageError`,
  whatever about the package keeps it out (an id already in the project, a
  dataset to add first, a stale recording, a different control parameter).
- **`LimelightProject.write` takes only a package name**: `.limelight`/`.ll`
  (a zip) or `.llf` (a folder); any other name is refused. Both forms take
  the path's place only once written whole.
- **`LL mpl-compare` runs the comparison**; it used to open the app, as
  `LL` did not know the command.
- **A figure is one thing: panels, one table or one map** (figo's rule);
  the writer refuses a figure that mixes them or has two tables or maps.
- **A map's GeoJSON layers go into figure packages.** A layer's file must be
  a `.geojson` file, read when the layer is made and held at
  `maps/<name>.geojson` (was `data/<name>`) in a report as in a figure
  package; `map_action_add_geojson_layer` takes no `id`.
- **lightspeed's drawing is `lightspeed.mpl.plot_series`** (and
  `SeriesPlot`), and `ss.axis_kind` replaces `lightspeed.axis_kind`, following
  lightspeed.
- **An integer or float control parameter says its `default`, `min` and
  `max`** (required keywords of `ControlParameter.integer`/`.float`, and
  required fields in the manifest), as a figure package's already did. A
  parameter is checked by one rule, `semantic.check_control_parameter`, when
  it is made and when its package is opened; a broken one raises
  `LimelightError` (was `ValueError` from the writer).
- **A table's x is one of its columns.** `csv_dataset` and `hdf_dataset`
  take `x=` (a column's name, or a `seriessource.Range` with `x_column=`
  for its column) in place of `index=`; `Index` is gone. A table without x
  is rows: a scatter or a line names the column it draws along, any column
  (a phase plot), as before. A table view shows the x column as the column
  it is, and no row numbers.
- **One set of x coordinates**: lightspeed's (`lightspeed.axis_x`). A date
  or datetime column is placed in days since 1970, as lightspeed places
  them, never as day ordinals; capture writes dates as `date` and
  `datetime` columns. `plot(large=True)` takes whole days. `ax.series`
  and the lightspeed hook take `show_missing=` for `missing_marker=`.
- **Writing a `.limelight`, and `LL bundle`, copy data with
  `seriessource.bundle`**, which verifies every copy against its checks
  before naming it: a file that changed is refused, nothing written.
- **A signature's `contentSha256` is `signedDigest`**: the hex of the 32
  bytes signed.

- **Datasets are seriessource recordings.** Each dataset is
  `datasets/<id>.ssrec` beside its files, and the manifest lists their paths
  (`"datasets": [...]`, ids unique); the `Source` types are gone.
  Columns read as seriessource's types (section 7.1), and a cell that does
  not parse raises. `csv_dataset` writes with `seriessource.RecordingWriter`;
  `hdf_array` without `dtype` takes the HDF5 dataset's type;
  `project.add_dataset` also takes a `RecordingSpec`.
- **Every array has block checks**, url files included; a zip is loaded
  confined and extracted whole, a `.llf` folder with `confine="checked"`.
  Whole-file hashing is gone. `LL bundle` copies a file only up to the extent
  its dataset checks, and refuses a file that changed.
- **Dataset packages are replaced by `.ssrec` files**: `write_dataset` and
  `read_dataset` (`.llds`, `.lldsf`, `.lldsf.local` retired). The `.local`
  names (`.llf.local`, `.figof.local`) are refused: a `.llf` or `.figof`
  folder may name files outside it.
- **Figure packages are format version 2**: each dataset an `.ssrec`, the
  full `dataSha256`; version 1 is refused with "rebuild". A project from
  before this release is refused with "rebuild" too.
- **Large series are drawn by lightspeed 0.1** (`lightspeed.plot_series`):
  timeSeries artists draw any dataset with an index, CSV included; axes
  follow `lightspeed.axis_kind`; pyramids are kept in lightspeed's default
  folder. A captured big `plot()` is written with `RecordingWriter` (a
  regular index only where every step is exactly equal); the
  `__lightspeed_plot_series__` hook records the spec it was given.
- **Line, scatter and stem artists read at most 1,000,000 rows**, and the
  columns one artist pairs come from one table of one dataset (capture
  copies anything else into the figure). A line breaks where a part does not
  join the one before.
- **Downloads and sign-in are seriessource's.** Host decisions move once
  from Limelight's settings to seriessource's `hosts.json`; downloads are
  kept in seriessource's folder (`$SERIESSOURCE_DOWNLOADS`); the CI token is
  `SERIESSOURCE_BEARER_TOKEN` / `SERIESSOURCE_BEARER_RESOURCE`. The app reads
  with downloads off and blanks a series not downloaded, offering Download.
- `LL verify` runs each dataset's `spec.verify()`; signatures are over
  `spec.signing_digest()`. A drawing error names its dataset.

### Removed

- **The `limelight-cli` command**: `LL <command>` is the command line
  (`limelight-gui` stays, as Windows' windowed launcher).
- **The `.ll` name for a package**: a package zip is `.limelight`, a
  folder `.llf`.
- **Ids nothing named**: those of axes (`AxisDataType(id=)`), artists
  (`LineArtist(id=)` and the rest), tables (`TableViewSpec(id=)`), maps
  (`MapSpec(id=)`, `map_action_add_dataset_scatter(id=)`), forms
  (`FormSpec(id=)`) and controls (`dropdown(id=)`, `slider(id=)`,
  `DropdownCtrlSpec(id=)`, `SliderCtrlSpec(id=)`), and their manifest
  fields. A figure, panel, view, control parameter and asset keep theirs:
  something names each.
- **The manifest's old language**: its evaluator (`dhall_subset`), its
  reference (`language-reference/`, which every package carried), the
  writer's rendering of it and the `dhall-to-json` fallback
  (`LIMELIGHT_DHALL_TO_JSON`).
- **Image signatures, provenance, fingerprints and derivation records.**
  `add_image` takes no `signers` or `provenance`: `LL verify` never checked an
  image's signatures, and nothing read the rest. An image from an SVG names
  the SVG the PDF places as its `svgPath`.
- **Raw manifest text as writer input**: an `AxesAction`, `FigureViewAction` or
  `MapAction` is made with its builder function; a string or a dict is no
  longer accepted, and `RawFigureViewAction` is gone.
- **Time control parameters** (`ControlParameter.time`): no control set
  one, and a figure package has none.
- **`ControlParameterDataType` is no longer exported**; make a parameter
  with `ControlParameter.discrete`, `.integer` or `.float`.
- **`StoryPdfRenderers` and `qt_app.story_pdf_renderers`.**
  `write_story_pdf(runtime, destination, figure_options=...)` draws the
  figures itself, through the new Qt-free `figure_render` module, so `LL pdf`
  starts no QApplication and a builder figure's preview needs no `gui`
  extra.
- **Reading packages written before a field existed.** A manifest without
  `page`, `spacing`, `typography` (or its pads, maths scale, maths font or
  syntax styles), `fonts`, `metadata`, `assets` or `codeTokens`, with one
  `margin`, a bare `discrete` axis or a span's old `label`, is refused.
- **`TimeSeriesArtist.transform` and the `Transform` type**: there
  was only `identity`. A hand-written time series artist names its column
  `series` (was `y`).
- **`FormSpec.frame`**, which nothing read.
- Unused helpers: `figure_package.FORMAT_VERSION`, `ZIP_SUFFIX`,
  `FOLDER_SUFFIX`, `package_kind`; `signing.private_key_to_pem` and
  `private_key_from_pem`; `LimelightPackage.list_files`.

### Fixed

- **`@figure(...)` and headings inside fenced code** were taken as a figure
  and a section, splitting the fence in two. The story's figures, blocks,
  sections and numbers now all come from its one Markdown parse; a
  `@figure(...)` in a list, a quote or a code block is text.
- **Story images and links whose text holds brackets**, as
  `![[Draft] Rig](rig.png)`, were not recognised, so the image was left
  pointing at a file outside the package.
- **Writing a report refuses a figure that does not fit its data**, as
  opening and `LL verify` do: a line of a column the dataset has not, text
  on a continuous axis. It used to be written and then refused by every
  reader. `project.write`, `figure_documents()` and `write_figo` check each
  figure with the reader's own check (`semantic.check_figures`).
- **A panel's x axis no longer depends on the constructor.** A panel given
  no `x_axis` gets one from its x column when its figure is added, whether
  it came from `Figure.line` or `Figure(panels=[Panel(...)])`: a time axis
  for moments and days, a continuous one otherwise. A `Panel` over a time
  column used to get a continuous axis, which every reader refused; and
  `Figure.line` looked at the table's x, not the column it named, so a
  phase plot over a timed table got a time axis.
- **`LL verify` refuses what opening refuses**: a story image that is not a
  declared asset passed verify and was refused by the app and `LL pdf`.
  The story is checked in one place, `semantic.check_story`, run by
  `LimelightPackage.checked` and by the writer, with the figures' checks
  (`semantic.check_package`).
- **`@figure(<figure id>)` places a report's own figure that has no views**,
  as it does one from a figure package: its document holds one plain view
  named after it, and the writer now checks the story against the
  documents' views. `add_figure_view(fig.view(id=fig.id))` is not needed.
- **`AxisDataType.discrete` takes no `unit`**: it dropped the one given,
  since a discrete axis has none.
- **`project.typography` set after the project is made** is written: the
  builtin fonts it names are declared when the manifest is made, not when
  the project is. Setting it used to fail at write with "names unknown
  font", and so did `write_figo` with a `FigureContext` whose typography
  named another builtin font.
- **A captured figure's `figsize` is its aspect.** `mpl_subplots(figsize=(w,
  h))`, and `plt.subplots` under `capture()`, record `h / w` as the figure's
  aspect; its width is still the column's. It was dropped, so the figure was
  drawn at the default aspect. `configure(size=...)` still wins.
- **A labelled GeoJSON layer is in the map's legend**, as a patch in its
  colours. matplotlib makes no legend entry for the layer's shapes, so it
  was left out, with a warning on every build. A map with nothing labelled
  no longer asks for an empty legend. A layer's document holds only the
  colours its author set; the defaults are the renderer's alone.
- **The command line's slips.** `LL --help` lists every command, from the
  commands' own help (it left out `json`, `bundle`, `desktop-entry` and
  `mpl-compare`). A package that is not there is "no such file or folder"
  (`INVALID missing.llf: no such file or folder`), not a bare path.
  `LL bundle --help` no longer offers a `.ll` zip.

## [0.0.29] - 2026-12-06

### Added

- **Local data: a `.llf.local` package names its HDF5 files rather than
  holding them.** `hdf_dataset(local_path=...)` records the file's path,
  SHA-256 and size; only a package written as a `*.llf.local` folder may
  have one, and the file is read where it is - so a long report can be
  rebuilt and proofed (`LL pdf`) over and over without copying its data in
  each time. A relative path is stored relative to the folder holding the
  package, so a package and its data can move together. A local reference
  is untrusted when read: network paths (UNC, URLs) are refused before
  anything is opened, only regular files are read, and the size and SHA-256
  are always checked. Digests are cached in the cache folder, so an
  unchanged file is not hashed again.
- **`LL bundle name.llf.local`** copies a package's local files in, after
  the same checks, and writes the self-contained `name.llf` (or, with
  `--out`, a `.limelight`/`.ll` zip). Remote files stay remote.
  `write_archive` bundles local files the same way. `LL bundle name.llf`
  checks a plain folder and zips it, to `name.limelight` by default; a
  dataset package's `.lldsf` zips to `.llds` the same way.
- **`.llf`** is the folder form of a package.
- **`FigureContext`**: the page, typography, preview dpi (150,
  `DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI`) and draft watermark (on) a figure
  renders its preview against before there is a project to ask.
  `FigureContext.default()` is an A4 page with the built-in typography;
  `FigureContext.from_project(project)` takes a project's own.
- **Figure packages: one figure, compiled, in a file of its own**, so each
  figure of a report can be its own build step. `fig.write_figo(path,
  views=..., context=...)` writes a captured figure, the views that go with
  it and its data as a `.figo` (zip), `.figof` (folder) or `.figof.local`
  (folder whose HDF5 data stays where it is), with a `preview.png` drawn for
  the context's page, typography and dpi and stamped DRAFT.
  `project.add_figure_package(path)` adds it to a report without the
  figure's script or matplotlib; a relative local path is rewritten relative
  to the project. The same figure writes the same bytes. A package is
  checked as it is read: every file's size and SHA-256, paths that stay
  inside it, the local-path rules, only Limelight's own data classes in its
  spec, and no Dhall imports.
- **Dataset packages: data several figures share, written once.**
  `write_dataset_package(source, path)` writes one dataset - a
  `csv_dataset(...)` (new: a CSV dataset made without a project) or an
  `hdf_dataset(...)` - as a `.llds` (zip), `.lldsf` (folder) or
  `.lldsf.local` (folder naming a local HDF5 file).
  `read_dataset_package(path)` hands out its columns as read-only numpy
  arrays; a figure that plots them (`plot`, `scatter`, `stem`, or
  `ax.series(package.source, column)`) refers to the package rather than
  copying the data, and its figure package records the reference.
  `project.add_dataset_package(path)` adds the dataset; figures that plot it
  are added after it, and are refused if they were drawn from other data. A
  retitled dataset does not make its figures stale: they check a digest of
  its id, index, columns and data only. `LL bundle` bundles a
  `.lldsf.local`. See `doc/design/dataset-packages.md`.
- **Figures written with the builders are packaged too**: a table or a
  map, as a `Figure`, is written with `fig.write_figo(path, views=...)`,
  as a captured figure is, and the report adds it with
  `add_figure_package`. Datasets from dataset packages are referred to,
  the rest carried. Its preview is drawn as `LL pdf` draws the figure, so
  it needs the `gui` extra. A map with a GeoJSON layer cannot be packaged
  yet.
- **Captured lines a control shows and hides.** `ax.plot(...,
  visible_when=parameter.when(value))`, and the same on `scatter`, `stem`
  and `series`. A parameter is made without a project -
  `ControlParameter.discrete(...)`, `.integer`, `.float`, `.time` - so the
  figure scripts and the report import one declaration. The preview draws
  what the figure first shows, the rest hidden and out of the legend.
- **Figures bring their control parameters.** A control made with
  `parameter.dropdown()` or `parameter.slider()` carries its parameter, as a
  `parameter.when(...)` match does, and adding the figure - captured or
  built - adds them to the project. Figure packages carry them (and, for a
  builder figure, those of its project it uses); `add_figure_package` adds
  them. `add_control_parameter` takes a `ControlParameter`, adds the same
  one once, and refuses a different one under a taken id.
- **Captured calendar axes.** Whole days on x - `datetime.date`s,
  `datetime64[D]`, a dataset package's `date` column - make a `CalendarDay`
  axis; whole months (`datetime64[M]`) a `monthOrdinal1970` one; instants
  stay UTC. A line drawn from a dataset package against an x the script
  made captures only the x.
- **`examples/example40_incremental/`**: a report built one figure at a
  time - the data parsed once, a step per figure writing a figure package,
  the report written as its bundle and proofed with `LL pdf`.

### Changed

- **`project.write(path)` writes the report, in the form its name says**:
  `.limelight` or `.ll` a self-contained zip, `.llf.local` a folder that may
  name local files, any other name a folder. It replaces `write_folder` and
  `write_archive`. Everything that can be checked - the story's figure
  views, its images, the maps' files - is checked before anything is
  written, so a failed write leaves the last report in place.
- **A map's GeoJSON layer names the file on disk**:
  `map_action_add_geojson_layer(file=...)` instead of a path in the
  package; `write` copies it in as `data/<its name>`. Example 20 writes its
  report in one call. A figure package refuses such a map, which it cannot
  carry yet.
- **`set_story_markdown`'s `base_dir` is needed only for relative image
  paths**; a story without one is set without it.
- **A view's limits and bands take numbers or ISO dates**: `fig.view()`'s
  and `figure_view_builder()`'s `xlim`, `ylim`, `vline`, `vspan` and
  `shade`, and the actions under them - `axes_action_set_x_limits` and
  `axes_action_set_y_limits` (replacing the four `_float_`/`_utc_time_`
  setters) and the window decorators, which absorb
  `axes_action_add_utc_time_window_decorator`.
- **A figure written with the builders is a `Figure`**, made without a
  project: `Figure(id=..., title=..., panels=/table_views=/map_specs=...,
  datasets=[...])`, or `Figure.line(...)` for one panel, naming the dataset
  packages (or datasets) it draws from. `fig.write_figo(path)` writes it as a
  figure package, as for a captured figure, and `fig.view(id)` builds its
  views. A figure step no longer makes a throwaway `LimelightProject`.
- **Datasets are made, then added, like figures.** `hdf_source` is now
  `hdf_dataset`, beside the new `csv_dataset`, each made without a
  project; `project.add_dataset(dataset)` adds one (it was `add_source`),
  and `add_dataset_package(path)` a dataset package. `add_csv_dataset` and
  `add_hdf_dataset` are gone: `project.add_dataset(csv_dataset(...))`.
- **A project's contents are read-only from outside.** `project.datasets`,
  `hdf_datasets`, `figures`, `figure_views`, `control_parameters`,
  `metadata`, `fonts` and `image_assets` are tuples, and `dataset_packages`
  and `code_tokens` read-only mappings: each is added to with its `add_*`,
  which checks it. `project.figure_specs` is gone: use `project.figures`.
- **`limelight` exports what a report's build scripts use.** Reading a
  package (`open_limelight`, `LimelightPackage`) is in `limelight.reader`,
  signing in `limelight.signing`, and the manifest's own types, which the
  builders make (`FigureSpec`, `FigureView`, `ArraySpec`, the
  `axes_action_*` functions and the like), in `limelight.writer`.
- **`limelight.build` for a report's build steps**: `run_here(__file__)`
  works from the step's folder, and `output_path(default)` is where it
  writes, the path the build gives it or the default. The examples'
  `common.py` files no longer each define them.
- **`project.add_figure(fig)` is the one way to add a figure** in a
  report, built or captured; it adds a built figure's datasets too, and
  refuses an id the report already has. It replaces `add_figure`'s keyword
  form, `add_line_figure`, `add_map_figure`, `fig.add_to(project)` and
  `add_mpl_figure`.
- **A figure package written without views holds one with the figure's
  id**, so a story places it as `@figure(figure-id)` with no `views=`.
  `project.add_figure_view` also takes a built view (`fig.view(...)`,
  `figure_view_builder(...)` or a `FigureView`), and refuses an id the
  project already has.
- **Every example's figures are figure steps and its story places views by
  id.** Example 01's table and example 31's two builder figures moved out of
  their report steps; example 02's frequency markers are the bode figure's
  own view; examples 20 and 31 keep their story in `story.md`. The reports
  are unchanged.

- **Examples 02, 10, 11 and 90 capture their figures** with matplotlib
  instead of the builders, and every figure is its own build step: example
  02's dropdown figures moved out of its report step, and the Scenario and
  Filter parameters are declared once, carried by the figure packages.

- **CSV doubles are written exactly.** A CSV dataset's doubles were written
  with 12 significant digits, so a large counter or a long timestamp lost
  digits; each is now the shortest text that reads back to the same value
  (`0.1`, `1.0`, `1234567890.1234567`). Every CSV's bytes, and so its
  fingerprint, change once. A non-finite double is still refused: use `None`.
- **`.ll` means a zip**, like `.limelight`: `write` makes a zip of a `.ll`
  name. Name folders `.llf` (or `.llf.local`).
- `LL verify` refuses a `.local` package: bundle it first.
- **`LL pdf` fails when a figure cannot be drawn.** The PDF is still
  written, with a notice where each such figure should be, but `LL pdf`
  prints `FAILED` with each figure's error and exits 1, so a build does not
  take a report with missing figures for a finished one. The app's
  File → Export to PDF is unchanged.
- `write_archive` refuses a `.llf` or `.llf.local` name, which are folders.
- **Every example is built a step at a time, with SCons**: `uv run scons
  -j8` builds them all into `_build/examples/`, a `.limelight` bundle and a
  proof PDF each (`uv run scons <name>` one). Each example is a folder with
  an `SConscript` listing its steps: its data written once as dataset
  packages, each figure a figure package of its own (captured, or written
  with the builders), then the report. SCons compares contents, so a step
  whose output comes out the same bytes rebuilds nothing after it; every
  step depends on the library's source too. The `create_exampleNN.py`
  scripts are gone. Example 20's map stays in its report step, and examples
  00 and 03, which have no figures, are one step each. Example 30's 400 MB
  source moves to `examples/example30_largedataset/_build/data/`; examples
  10's and 11's raw data to `raw/` in their folders. `scons` is a dev
  dependency.
- `write_archive` writes the same bytes for the same project (sorted
  entries, fixed times), and makes its folder if it is missing.

### Removed

- `add_discrete_control_parameter`, `add_integer_control_parameter`,
  `add_float_control_parameter`, `add_time_control_parameter`, and
  `add_control_parameter(id=, label=, data_type=)`: make the parameter with
  `ControlParameter.discrete(...)` and the like, and let the figure using it
  bring it, or `add_control_parameter(parameter)`.
- `add_line_figure`'s and `add_map_figure`'s `controls=`, `form_title=` and
  `form_caption=`: they take `forms=[FormSpec(...)]`, as `add_figure` and
  `fig.configure` do.
- `figure_view_action`: build the view with `fig.view()` or
  `figure_view_builder()`, whose methods take `panel=`.
- `write_folder`, `write_archive` and their `schema_dir=`: `write`.
- `project.story_figure(...)` and `FigureViewBuilder.story(project)`, which
  added a view while the story's f-string was built, under ids like
  `figure-view-3` that depended on call order. Let the figure package bring
  the view, or add it with `add_figure_view`, and write `@figure(view-id)`
  in the story - which can then be a plain Markdown file.

### Fixed

- A story whose `@figure(...)` names no figure view - often a figure's id
  where a view's belongs - is refused when the report is written and by
  `LL verify`, not first by `LL pdf` or the app. The message says when the
  name is a figure's.
- A discrete control parameter without a default, or a number or time
  parameter without a minimum or maximum, no longer fails `verify` and the
  app with a `KeyError`: the manifest leaves an empty optional out, and
  they read it as absent.
- A captured plot of a dataset package's `date` column is drawn at its
  dates, on a calendar-day axis; it was drawn near the year 3990, its day
  ordinals read as UTC date numbers.
- UTC limits and windows on a monthly calendar axis land on their months.

- **A view's x window on stacked, linked panels.** `fig.view().xlim(...)`
  (which aims at the top panel) was ignored when panels share an x-axis:
  only the panel labelling the axis - the bottom one - applied its window.
  Now a window set on any linked panel is the window of them all, in the
  app and in `LL pdf`.
- **Large series in a static drawing (`LL pdf`) follow the x window.**
  Each series' redraw-on-zoom was dropped as soon as its panel was drawn
  (matplotlib holds the callback weakly), so a series on another linked
  panel kept the whole range behind a zoomed axis, at the whole range's
  coarse resolution.

## [0.0.28] - 2026-11-15

### Added

- **`limelight-gui --dbg-server [PORT]`: drive the open window from
  outside.** A loopback-only HTTP server (port 8731 by default) for a script
  or agent iterating on a package: `POST /reload` after a rebuild,
  `POST /scroll-to` a figure or section, `POST /open-figure` to pop one out,
  and `GET /logs` / `GET /timing` for recent log and timing lines. Commands
  run on the window's own thread, so each answer says what actually
  happened. It implies `--debug-timing`, binds only 127.0.0.1, and has no
  authentication - a development aid, not a service.
- **Horizontal lines and bands: `AxesDecoratorHSpan`**, written with
  `axes_action_add_y_axis_window_decorator` - the y-axis counterpart of the
  VSpan, a dotted line when its bounds are equal and a shaded band when not.
- **Decorators take a style.** VSpans and HSpans (and the writer's
  `axes_action_add_axis_window_decorator` and
  `axes_action_add_utc_time_window_decorator`) take `color`, `alpha` and
  `linewidth`.
- **Filled lines.** A `LineArtist`'s `fillColor`, `fillAlpha` and
  `fillBaseline` shade the area between the line and the baseline; with
  `drawStyle = stepsPost` and regularly spaced samples it draws as a
  histogram. The legend shows the fill's colour.
- **Scatter marker edges.** `ScatterArtist`'s `edgeColor` and `edgeWidth`
  set each marker's outline, white and 0.45pt by default; `edgeWidth = 0.0`
  gives a dense cloud without a web of outlines.
- **Build figures with ordinary matplotlib calls.**
  `limelight.mpl_capture.subplots` (also `limelight.mpl_subplots`) is
  `plt.subplots` with every Axes wrapped: `plot`, `scatter`,
  `fill_between`, `axvspan`/`axhspan`, `axvline`/`axhline`, limits, labels
  and scales draw a normal preview *and* record the same calls, in
  matplotlib's own call shapes (format strings, `plot(y)`, `lw=`, ...), and
  `project.add_figure(fig)` turns them into the interactive figure, its data
  registered once however many panels share it. `sharex`/`sharey` and
  `height_ratios` carry over; a grid of more than one column keeps the
  layout matplotlib gave it, a scatter has a colour bar exactly when the
  script made one, a panel has a legend exactly when the preview does, and
  dates on x make a time axis. `with limelight.mpl_capture.capture()` does the
  same for an unmodified script's `plt.subplots`, and its `plt.plot`-style
  pyplot calls. Whatever the interactive
  figure cannot show still draws in the preview and raises an
  `MplCaptureWarning` saying what will differ - nothing is dropped silently.
- **Large series from matplotlib-style scripts.** Millions of points go
  through lightspeed rather than matplotlib and CSV: drawn as its zoomable
  min/max envelope in the preview, through the same code the app uses, and
  written as an HDF5 source with a `TimeSeriesArtist`. `ax.series(source,
  "column")` plots a source declared with the new `limelight.hdf_source(...)`
  (added to the project with the figure, or with `project.add_source`); a
  `plot()` of 200,000 points or more (`mpl_capture.LARGE_SERIES_POINTS`;
  `large=` overrides it) is written to HDF5 for you, in a temporary folder
  unless `CapturingDataset(build_dir=...)` names one; and an unmodified
  lightspeed script's `lightspeed.mpl.plot_series(ax, spec)` is captured
  through lightspeed's plot-series hook. Needs lightspeed-series 0.0.3.
- **`limelight-cli mpl-compare SCRIPT`** (and `limelight.mpl_compare.compare`):
  runs a matplotlib script plainly and under `mpl_capture.capture()`, and
  draws each figure both as matplotlib does and as Limelight does from the
  captured package, at the same size and point scale - a PNG of each, a
  difference image, a side-by-side, the share of pixels that differ, and
  every capture warning, in `report.md`.
- **Captured stem plots and categorical axes.** `ax.stem(...)` records a
  stem artist (its colour and baseline), and strings on an axis
  (`ax.plot(["north", "south"], ...)`) make it a discrete one, in
  matplotlib's first-appearance order, on x or y.
- **`FigureViewBuilder.vspan()`/`.hspan()`**: a band across a view's panel
  between two x (or y) values.
- **A captured figure can carry forms** (`fig.configure(forms=[FormSpec(...)])`),
  and a captured categorical axis takes its categories from matplotlib's own
  axis, so ones declared with `ax.yaxis.update_units([...])` and never drawn
  keep their row.
- **Every one-character matplotlib marker** (`.`, `,`, `d`, `X`, `1`...`4`,
  `|`, `_` and the rest) is a valid `marker`; before, only twelve were.
- **`Index.regular_float(origin, step)`**, a regular index whose step is not
  a whole number: a uniformly sampled series' x.
- **Shared y-axes.** Panels whose `yAxis` names the same `shareGroup` now
  pan and zoom together on y. A y-axis without one is still independent.
- **`AxesSpec.legend`**: `Some False` leaves a panel's legend out.
- **`drawStyle = stepsMid`**, a step halfway between samples, as
  matplotlib's `steps-mid`.
- **`ScatterArtist` takes `alpha` and `size`** (one marker area for every
  point, when `sizeBy` gives none), and `colorbar` and `colorLabel`: a
  numeric `colorBy` still draws a colour bar by default, now labelled
  `colorLabel` when given; `colorbar = Some False` leaves it out. A panel
  placed by `frame` keeps its frame, with the bar just beside it.
- **`FigureViewBuilder`**, from `figure_view_builder(...)` or a captured
  figure's `.view()`: a figure view written as one chain -
  `.xlim()`, `.shade()`, `.shade_regions()`, `.vline()`, `.hline()`,
  `.annotate()`, then `.story(project)`.

### Changed

- **A decorator's label is now `floatingLabel`** on `AxesDecoratorVSpan`
  and `AxesDecoratorRect`, as on the new `AxesDecoratorHSpan`. A dhall file
  that sets `label` on one of them needs the new name, and the new optional
  fields; the Python writer's `label=` argument is unchanged. Packages
  written before still open with their labels. Hand-written dhall
  `AxesSpec` records need the new `legend` field (`None Bool`).

## [0.0.27] - 2026-11-15

### Changed

- **The large-series cache is now its own package,
  [lightspeed-series](https://pypi.org/project/lightspeed-series/).** The
  min/max level-of-detail pyramids, their HDF5 cache and the zoomable
  envelope plot were `limelight.largeseries`; they are now `lightspeed`, a
  dependency (`lightspeed-series[mpl]` 0.0.2 or later), so other projects
  can use them too, with or without matplotlib. Nothing changes for a
  reader: the cache stays in Limelight's cache directory
  (`LIMELIGHT_CACHE_DIR` still moves it), and caches already built are used
  as they are, not rebuilt. Code that imported `limelight.largeseries` should
  import `lightspeed` instead; `LargeSeriesError` is now `LightspeedError`.

## [0.0.26] - 2026-11-08

### Fixed

- **Updating from inside the app no longer fails where there is no pip.**
  A virtual environment made by uv has no pip, so *Upgrade Now* ran
  `python -m pip` and stopped with "No module named pip". It now upgrades
  such an environment with `uv pip install`, and says plainly when neither
  pip nor uv is there.
- **A source checkout is not offered a release over the top of it.** An
  editable install (`pip install -e`, `uv sync` in a checkout) runs the
  checkout's own code; the update dialog now says so and gives the command
  that updates it (`git pull && uv sync --all-extras`), with no *Upgrade
  Now* button.

## [0.0.25] - 2026-11-07

### Added

- **Signing in to fetch remote data.** A host that answers `401` with a
  Bearer challenge is signed in to with the device flow: Limelight shows a
  code, opens the site's own page (never a pre-filled link) and waits for
  the reader to approve, off the GUI thread. Discovery follows RFC 9728 and
  RFC 8414, and the token is asked for one resource only (RFC 8707). It is
  tight on purpose: https only, a redirect to http is refused, the sign-in
  server must be on the data's registrable domain (no override), and a
  token goes only to its resource - dropped on a redirect to another origin.
  A sign-in can be remembered in the OS keychain (`keyring`); with no
  keychain it lasts until Limelight quits, and is never written to a file.
  403/404 say the account cannot read the data, 409 that it has changed,
  and 429/503 with `Retry-After` are waited out (up to 120 s, 3 tries).
- **The window says where its data comes from.** A bar shows "Loading data
  from <host>…" while fetching, then "Data from <host> · signed in as …"
  with Sign out, for as long as the package is open.
- **`LL login <url>` and `LL logout <resource>`.** `verify` and `pdf` use
  the stored sign-in, and print progress and every URL to stderr. In CI,
  `LIMELIGHT_BEARER_TOKEN` gives one token for `LIMELIGHT_BEARER_RESOURCE`.
- **File › Settings › Data from the internet** lists remembered hosts
  (Forget), sign-ins (Sign out, which revokes the token) and can delete
  the downloaded data.

- **Writing a package for a remote file without a copy of it.**
  `add_hdf_dataset(remote=RemoteFile(url, sha256, size_bytes), shapes=...)`
  describes an HDF5 file the writer never downloads: `shapes` gives each
  dataset's numpy dtype and shape, as
  `{"/values": ("f8", (T, R)), "/status": ("u1", (T, R)), "/time_us": ("i8", (T,))}`.
  The bindings - datasets, columns, status datasets, row counts, an
  irregular index's coordinate array - are checked against those, with the
  messages a file would give; signatures are over the declared SHA-256. The
  manifest is byte for byte the one `hdf5_path` + `url` writes for the same
  file. Only the codes inside a status dataset go unchecked until `LL verify`
  checks the real file, which it does once the file is downloaded. Give one
  of `hdf5_path` and `remote`, not both. `sign_digest` signs a document from
  its SHA-256.

### Changed

- **Remembered hosts are exact hosts, Allowed or Blocked.** The download
  prompt now comes after the window is shown, has no default button, shows
  each host with its registrable domain in bold (IDN hosts as punycode and
  Unicode), and remembers Download as Allowed and Don't download as Blocked.
  Each `trustedDownloadHosts` entry in the app's settings becomes an Allowed
  host **for itself only: its subdomains are no longer covered**. A
  `limelight-setting.json` (in the working folder or elsewhere) can no
  longer allow a host.
- **`--allow-downloads` no longer reaches Blocked hosts.** It consents to
  hosts not yet decided; a host Blocked in Settings is refused even with it.
- `keyring` and `publicsuffixlist` are new dependencies.

## [0.0.24] - 2026-11-07

### Changed

- **Date axes fit their width and say only what each tick needs.** A date
  axis now has as many ticks as its labels leave room for - fewer in a
  narrow column, more in a wide window, recounted on every zoom - so labels
  no longer run into each other. Ticks are labelled at their own
  resolution: `2028` for years, `Jan 2025 · Apr · Jul` for months, `7 Nov`
  for days, `12:00` for times. The larger unit is said under the first tick
  and wherever it changes, not on every tick. Dates read day-month-year
  (`5 Nov 2026`). Monthly calendar axes follow the same rules, and are no
  longer slanted.

### Fixed

- **Several time series in one panel all show.** Each series used to set
  the panel's x range to its own extent as it was drawn, emptying the ones
  before it, so a panel of recordings kept one per file showed only the
  last - and a PDF never showed the others. The panel now opens on every
  series in it, and in the panels sharing its x axis.

## [0.0.23] - 2026-11-07

### Added

- **Sample status.** An hdf array can name a status dataset beside its
  values - one integer code per sample - and its source a table of what the
  codes mean: `valid`, `skip` (no sample expected: the line joins across it,
  unmarked) or `absent` (expected and not there, for the reason a label
  gives: the line breaks, and the gap is marked with the code's own marker
  and colour, and named once in the legend). Tables show an absent cell's
  label; a CSV export leaves skipped and absent cells empty. In the writer:
  `StatusCode`, `hdf_array(..., status=..., status_column=...)` and
  `add_hdf_dataset(..., status_codes=[...])`. `LL verify` fails on a code
  the table does not declare.
- **HDF5 data on the web.** An hdf source can name its file by URL, with the
  file's SHA-256 and size in bytes, instead of carrying it:
  `add_hdf_dataset(..., url="https://...")`. The manifest's
  `IndexedTableFromHdf5` has a new `remote : Optional RemoteFile`. The app
  asks before downloading, keeps a download only if it is exactly the
  described bytes, and stores it by digest in the user's cache folder. Figures
  and tables from a file that isn't downloaded say so in place.
- **File › Settings,** with the domains to always download data from
  (each covers its subdomains). The download prompt can add a domain to it.
- **`--allow-downloads`** for `LL verify` and `LL pdf`. Without it they
  download only from trusted domains, and `verify` reports an undownloaded
  file as `UNCHECKED`.

### Changed

- **Missing samples are pointed out at every zoom.** Zoomed out, a bucket
  holding a missing sample - a NaN, or an absent status code - now gets a
  small tick along the foot of the axes, in the kind's colour; before, only
  the zoomed-in view marked them. A time series' `missingMarker = none`
  still turns all marks off.
- **The large-series cache is rebuilt once** (schema 3: each bucket records
  which kinds of missing sample it holds).

### Fixed

- **The sdist no longer ships an empty `key.txt` or `.vscode/launch.json`.**

## [0.0.22] - 2026-10-27

### Added

- **A discrete y-axis.** Line and scatter artists can draw text values
  against a discrete y-axis, one row per category, as a raster of events.
- **A discrete axis can declare its categories.**
  `AxisDataType.discrete(categories=[...])` fixes the order of its rows (or
  columns) and keeps a row for a category nothing draws; a panel with a
  value outside them says so in place of its plot. Left out, categories follow first appearance. The
  manifest's `discrete` now carries `{ categories : List Text }`; a bare
  `discrete` from an older package still reads.
- **A line artist can draw its markers alone,** with `linestyle="none"`
  and a `marker`.

### Changed

- **Syntax styles are explained without forecast's names.** The README has
  a section on them, the docstrings and the Dhall reference use neutral
  examples and say a later name in a label wins over an earlier one, and
  code token positions are documented as Unicode code points. The signal
  filters example labels its maths and a Python listing, with tokens from
  Python's own `tokenize`. `SyntaxStyle` is exported from `limelight`.

### Fixed

- **A discrete axis numbers its categories once for the whole panel.** Each
  artist used to number its own, so two artists showing different
  categories drew them on top of each other, under one artist's tick labels.
  Stacked panels sharing a discrete x-axis number its categories once too,
  so one panel's tick labels no longer name another's points. Panels with
  no `shareGroup` link a discrete x-axis only with one of the same
  categories, and a row that draws nothing numbers no category.
- **An axis with no label no longer stops a figure drawing.**
- **A syntax style's slant applies to the whole token, alike on screen and
  in the PDF.** Upright now straightens lower-case Greek and accented
  letters (`\alpha`, `\vec{v}`) on screen too, and italic slants capital
  Greek and other maths on screen as it already did in the PDF; a letter
  that is maths italic already keeps its glyph.

## [0.0.21] - 2026-10-18

### Added

- **Tables read as part of the document.** A table view takes a `rowLimit`,
  and a `ColumnFormat` a width - auto, millimetres or a share of what is
  left - set as Typst tracks in the PDF and sized to the view in the app.
  Cells are typed by their array's dtype, so format specs apply and numbers
  align right; headers show each array's label and unit. In the PDF a table
  runs across pages, repeating its header. In the app a table is no bigger
  than its content, has no row numbers when it is part of the document, and
  keeps the page's colours under a dark desktop theme. Tables are numbered
  on their own, as Table N, and listed in a Tables tab of their own.
- **Line artists** take a `linewidth` and a `drawStyle` (straight,
  `stepsPre`, `stepsPost`). A log y-axis is drawn on a log scale, labelled
  at 1, 2 and 5 times each power of ten.
- **A maths size.** A story's typography has a `mathsScale`: maths is set at
  that multiple of the size of the text around it, by MathJax on screen and
  by Typst in a PDF, so a document of long equations can set them smaller
  than its prose. A document without one sets maths at its text's size.
- **A maths font.** A story's typography has a `mathsFont`, one of the maths
  fonts Limelight knows: `new-computer-modern` (the default, and what a
  document without one gets) or `fira`, a sans-serif that sits with the
  default Ubuntu text. Limelight ships Fira Math for the PDF and MathJax's
  build of it for the screen.
- **Syntax styles.** A story's typography has a `syntax` list styling the
  names and words a tool has labelled in its maths and code: a colour, a
  weight and a slant for a kind of token (`variable`, `variable.state`) or
  one name (`symbol.cash`). Each property comes from the most particular
  style that sets it. A reader can override any style by name in the
  `syntax` object of `limelight-setting.json`; File > Document Information
  lists them and where each comes from.
- **Labelled tokens in maths and code.** A story labels a token in maths
  with `\llrole{variable.state symbol.cash}{\text{cash}}` and inline code
  with `` `cash`{role="variable.state symbol.cash"} ``; both are set in
  their style on screen (MathJax) and in the PDF (Typst), including inside
  tables. A label with no style is set plain.
- **Labelled code blocks.** A code block's tokens travel in a file of their
  own, `story/code/<id>.json` (`{"tokens": [[line, start, length, label],
  ...]}`), declared in the manifest's new `codeTokens` list and named by the
  fence: ```` ```forecast {tokens=source} ````. The code stays as written; each
  token is set in its label's style on screen and in the PDF.
  `Project.add_code_tokens` writes them; `LL verify` checks the files. A
  fence naming tokens that are missing or unreadable is set plain.

### Changed

- **Figure and table numbers are worked out from the story** when a package
  is read; `FigureView` and `ImageAsset` no longer store `storyNumber` or
  `index`.
- **A figure taller than the page is drawn narrower** on a paged story, so
  its height fits the page with room for its heading and caption, its
  labels still at the body's size. It was cut off at its top and bottom.
- **A large series is not requeried** for the range and bucket count it is
  already drawn at, when its axes, or axes shared with them, are set again.
- **Maths is set without a network.** The story view used to load MathJax
  from a CDN, so a document's maths was not set offline. MathJax 4.1.3 and
  its fonts now ship with Limelight (`src/limelight/assets/mathjax`, about
  20 MB, written by `packaging/vendor_mathjax.py`).

## [0.0.20] - 2026-09-29

### Changed

- **A story's PDF is set by Typst.** File > Export to PDF and `LL pdf` write
  the story's Markdown out as Typst and compile it, where they used to print
  an HTML page from Qt WebEngine. Figures are drawn by matplotlib straight to
  PDF and placed as they are, so they stay vector and carry the document's
  fonts; TeX maths is converted to Typst's and set without MathJax, so an
  export no longer needs a network. A continuous page is one sheet as long as
  the story. A horizontal rule (`---`) starts a new page on a paged story.
  The `gui` extra now brings `typst` and `tex2typst`.
- A figure's line, scatter or band with more than 5000 points is drawn into
  the PDF as a 300 dpi image, with the axes and text around it still vector,
  so a dense plot does not make the document slow to open. `LL pdf
  --rasterize-above POINTS` (or `never`) and `--raster-dpi DPI` change that
  for one run; `rasterizeAbovePoints` (`null` for never) and `rasterDpi` in
  the `pdf` block of `limelight-setting.json` change it for both the command
  and File > Export to PDF.

## [0.0.19] - 2026-09-22

### Changed

- **A figure's forms are FormSpecs, and it can have more than one.** The
  manifest has always given a figure a list of forms, each with its own
  `id`, `frame`, `title`, `caption` and `controls`; the writer folded
  `controls=`/`form_title=`/`form_caption=` into at most one, named after
  the figure and never placed. `FigureSpec.forms` is now that list and
  `FormSpec` carries the whole record, so a figure can group its controls
  into several titled forms and place one by a frame. `add_figure` takes
  `forms=[FormSpec(...)]`; `add_line_figure` and `add_map_figure` keep
  `controls=`, `form_title=` and `form_caption=` as the one-form case.
- A figure view's action can aim at any panel, not only the first:
  `figure_view_action(figure_id, action, panel=2)`. `panel_axes_id` is the
  naming rule it and the writer share, and `FigureSpec.panel_ids()` reports
  the id of each panel, including one that named its own, for a
  `FigureViewAction(ref=...)` written directly. Setting limits on or
  decorating a second panel was not possible before.
- An axis can be given an `id` (`AxisDataType.continuous(..., id="time")`);
  it used to be named after the figure and the panel's place in it, with no
  way to say otherwise.
- `TimeSeriesArtist.transform` is a field rather than an assumption the
  renderer made. `identity` remains the manifest's only Transform, so
  nothing changes in a package.

## [0.0.18] - 2026-09-22

### Added

- Launching Limelight with no package offers the packages you last had
  open, with the most recent selected, alongside the buttons for choosing a
  file or a folder.

### Changed

- A recent package that has been moved or deleted is dropped from the list
  rather than offered: the File > Recent menu prunes them each time it is
  built, not only at startup.
- **A figure is a list of panels, each said in full.** The writer's figure
  model now mirrors the manifest's: `FigureSpec` is the manifest's
  FigureSpec field for field - `id`, `title`, `caption`, `size`, `panels`
  (its `axesSpecs`), `map_specs`, `table_views` and the form - and a `Panel`
  is a whole `AxesSpec`: lines, scatters, stems and time series, its own
  `actions` (the limits and decorators the `axes_action_*` helpers build),
  `title`, `caption`, `x_axis`, `y_axis`, `data`/`x`, `id`, `height` and
  `frame`. Before this, only lines could go on any panel but the first, and
  a panel could not be titled, bounded, decorated, or drawn from another
  dataset.
- `Project.add_figure(id=, title=, panels=[Panel(...), ...])` is the
  constructor for a figure of any number of panels. `add_line_figure` is now
  only the one-panel case, and no longer takes `y2`, `y2_axis`,
  `panel_height` or `panel_frame`: **this breaks authoring scripts that used
  those**, which become a second `Panel` passed to `add_figure`, or `height`
  and `frame` on the panel.
- A panel with a `title` of its own is drawn with it; a figure's title still
  sits over its first panel.
- Panels no longer have a share group forced on them. As before, panels
  whose x-axes name no `share_group` pan and zoom together; a panel that
  names one of its own now stands apart, which is what side-by-side panels
  want.

## [0.0.17] - 2026-09-22

### Fixed

- The large-series cache is safe to share between processes. Two Limelights
  on one machine - two windows on a package, or the app and `LL` at once -
  used to write the cache's index over each other, losing entries, and both
  build the same pyramid; on Windows the second could fail replacing a file
  the first had open. A build now takes a lock named for its series (a file
  under the cache's `locks/`), so the second process waits, showing the wait
  in the status bar, and then finds the cache ready; index updates and font
  instancing take a lock the same way. Adds a dependency on `filelock`.

## [0.0.16] - 2026-09-22

### Changed

- The Story tab no longer repeats the project title above the story; the
  window title and Document Information carry it.

## [0.0.15] - 2026-09-21

### Added

- **Document Information** has a Typography tab - every declared font,
  whether this machine has it on screen and in figures, and every text
  style with the family and file it really gets, marked when a whole stack
  is missing and a renderer substituted its own default - and a Spacing tab
  with the page and the column's rhythm.
- The `typography` block sets two of the figures' distances, in points:
  `axisLabelPadPt` between an axis and its label, `figureTitlePadPt`
  between the axes and the title. Both default to matplotlib's (4 and 6),
  and a document written before them reads as having those.

### Fixed

- The y labels of stacked panels line up: the label of a panel with wide
  tick labels used to sit further out than its neighbours'.

## [0.0.14] - 2026-09-21

### Added

- **A document sets its own type.** The story's `typography` block says how
  every kind of text is set - `body`, `heading1`-`heading3`, `code`,
  `caption` and `captionLabel` (the "Figure 3."), `figureTitle`,
  `axisLabel`, `tickLabel`, `legend`, `annotation`, `badge`, `tableHeading`,
  `tableHeader`, `tableCell`, `tableNote` - each a stack of fonts, a size in
  points, a weight and a slant, plus the body's `lineHeight`. The story
  panel, the PDF and the figures all draw from it, so a document reads the
  same on every machine. The writer emits the full block; `Typography` and
  `TextStyle` (`limelight.typography`) change it.
- **Fonts travel with the document.** The manifest's `fonts` list declares
  each font as `builtin` (shipped with Limelight: Ubuntu, Ubuntu Mono, Noto
  Sans, DejaVu Sans, DejaVu Sans Mono), `system` (the reader's, by family
  name; used where present and skipped where not) or `bundled` (static
  files in the package with their licence, fingerprinted like a source's
  files). A text style's stack is tried in order, for a whole face the
  machine lacks and for single glyphs a face has not got, and its last font
  must be builtin or bundled. `Project.add_builtin_font`, `add_system_font`
  and `add_bundled_font` declare them.
- `verify` checks the typography names declared fonts, every stack ends in
  a guaranteed one, and a bundled font's files are present, match their
  fingerprints, are static (not variable) and come with their licence.

### Changed

- The default face is Ubuntu, falling back to Noto Sans, for prose, captions
  and figures alike, and Ubuntu Mono for code; it used to be whatever the
  desktop's UI font was (Segoe UI on Windows, Noto Sans headless), so the
  same package rendered and printed differently by machine. The shipped
  fonts add about 4 MB to the package.
- Figure text is set per figure from the document's typography rather than
  through matplotlib's process-wide rcParams, so two documents open in tabs
  keep their own type. Bold in figures now works with a variable system
  font: the weights a document asks for are instanced from it, once, into
  the cache directory.
- A table view's column headers are bold by default (`tableHeader`), as the
  story's own tables already were.
- The caption's "Figure 3." is a `<span class="limelight-caption-label">`
  rather than `<b>`, set by `captionLabel`.
- A UTC tick label's time is as long as the ticks need: `HH:MM` while every
  tick is on a whole minute, seconds once one is not, milliseconds once one
  is off a whole second. Ticks a few hours apart read `12:00` rather than
  `12:00:00`.

## [0.0.13] - 2026-09-21

### Fixed

- Help ▸ Check for Updates on a pip or uv install upgraded the bare
  `limelight-app`, which since 0.0.10 is the library without Qt, so the
  app it had just updated could not start. The upgrade now names
  `limelight-app[gui]`. A copy already caught by this is repaired with
  `uv tool install --force "limelight-app[gui]"` (or the pip equivalent).

## [0.0.12] - 2026-09-21

### Added

- A missing sample (a NaN cell) is marked with a small red cross at its x,
  at the height of the last good sample before it, once the view is zoomed
  to raw samples; zoomed out, a bucket's good samples draw and there is
  nothing to mark. Line artists mark their NaN cells the same way. A new
  `missingMarker` on line and timeSeries artists (`cross`, the default, or
  `none`) turns it off per artist.
- **Debug mode** (View ▸ Debug Mode, Ctrl+Shift+D, or the Debug button on a
  figure's toolbar): one flag every view reads. With it on, each
  large-series plot carries its badge (raw samples, or ~N samples per
  bucket) and each static figure in the story shows what its last render
  cost; with it off the document reads as a document.
- The story's status bar counts a render burst ("Rendering figures: 3 of
  12") and says how long it took once it lands. Under a figure, "Rendering…"
  shows while its render is out. Static renders log their worker time and
  total time to the timing probe (`--debug-timing`).

### Changed

- A UTC axis labels every tick on two lines, the full time over the date,
  instead of a bare "30" between "16:02" and "16:03" with the day in the
  corner. A view of a few seconds shows milliseconds; a view of whole days
  keeps only the date.
- A story figure re-renders only when the column's width changes, and not
  for a change under 8 px; a height-only resize (its own, after each
  render) no longer schedules the next render.
- Axis labels are a step smaller, level with the tick numbers.

## [0.0.11] - 2026-09-20

### Fixed

- The app no longer crashes opening a story whose page is about as tall as
  the window. A figure's height follows the column's width, so with the
  vertical scrollbar shown only as needed the column could be caught between
  two states - bar shown, figure shorter, no bar needed; bar gone, figure
  taller, bar needed - and Qt resolved each inside the other until the stack
  overflowed (a segmentation fault). The story's vertical scrollbar is now
  always shown, so the column's width does not depend on the page's height.

## [0.0.10] - 2026-09-19

### Changed

- **Qt is now the `gui` extra.** `pip install "limelight-app[gui]"` installs
  the desktop app and `LL pdf`; plain `pip install limelight-app` is the
  library and the rest of the CLI, without PySide6. The app and `pdf` say
  which extra to install when it is missing.
- **A time index with an absolute UTC origin is drawn on a UTC axis**, in
  matplotlib date numbers (days since 1970-01-01), the coordinate space the
  UTC axis limits and decorators already used. A `regularTime` index used to
  resolve to seconds (or its unit) since 1970 and `irregularIndexTime` to its
  raw coordinates, so a series and its own limits sat on different axes and
  neither got a calendar axis. A relative index still resolves to elapsed
  time in its unit. Every `timeSeries` axis other than `monthOrdinal1970`
  now gets the date formatter, and hover shows a UTC instant.
- A relative time index on a `timeSeries` axis is refused by `verify` (it
  would read as dates near 1970); use a `continuous` axis with the unit as
  its label. `add_line_figure` with no `x_axis` infers a `timeSeries` axis
  only from an absolute time index, a number line otherwise.
- The large-series cache stores the file's own coordinates and is not
  rebuilt when the axis they are drawn on changes (`SourceSpec` carries the
  `x0`/`dx` mapping for irregular sources too). Level buckets are NaN-aware:
  a NaN sample is a gap, and only a bucket with no samples at all is NaN.
  Cache schema version 1 → 2; existing caches are rebuilt.
- Negative tick labels use a hyphen-minus (`axes.unicode_minus` off), so they
  no longer render as boxes where the story font lacks U+2212.
- `limelight-v1-02-datasets.dhall`, an unused duplicate of the dataset
  types, no longer ships in packages.

### Added

- An hdf array can bind **one column of a 2-D dataset** (`column = Some j`;
  `hdf_array(..., column=j)`), so a file laid out rows × columns is
  referenced as it stands. Each column gets its own cache.
- `verify` (and `add_hdf_dataset`) check hdf bindings against the file: the
  dataset exists, is 1-D or 2-D as bound, the column is in range, and every
  array of a source is the same length.
- `EpochOffset.from_unix_ns/us/s` and `from_datetime`, and `to_unix_ns`.

## [0.0.9] - 2026-09-16

### Added

- A package can carry metadata: a top-level `metadata` list in the manifest
  of `{ name, type, value }` entries, the types being `int`, `float`,
  `datetime` (ISO 8601), `string` and `version` (semantic). `verify` checks
  each value reads as its type; `LL meta <package>` prints them as a JSON
  list with typed values; `summary` and the app's Document Information list
  them. `project.add_metadata(name, value)` types an entry from its value.

### Changed

- Figure text has a hierarchy: axis labels at the story's size, tick numbers
  and legends a step smaller, and the title at the body size in bold rather
  than larger than the story's headings. Decorator, annotation and arrow
  labels are the same small step, and the large-series badge smaller still,
  all relative to the story's size rather than fixed point sizes.
- `set_story_markdown` requires `base_dir`, what relative image paths in the
  story resolve against; it used to default to the working directory.
- A figure's pop-out window and Explore view open at the figure's own size
  (its `size`, or the column and its panel count), shrunk to fit the screen.
- `largeseries.SourceSpec` states every field; `SourceSpec.uniform(...)` and
  `SourceSpec.irregular(...)` build the two kinds. A uniform grid's `dx`
  must be positive.
- Building a large-series cache checks that an irregular x array is sorted,
  raising `NonMonotonicXError` at the first sample that steps back; every
  range query relies on it, and used to be quietly wrong when it was not.
- `targetBuckets` on a time-series artist now caps the envelope's resolution
  (one bucket per pixel column by default); it had been read and ignored.
- The `frame` of a MapSpec, TableViewSpec and FormSpec is optional, and the
  writer no longer emits a placeholder for it.

### Fixed

- `verify` rejects a time-series artist over a source with a calendar index,
  which the app could not draw and used to fail on when the figure opened.
- Check for Updates tells a uv tool install by the receipt uv leaves in its
  environment, rather than by the look of its path.

## [0.0.8] - 2026-09-14

### Added

- Help > Check for Updates... looks up the latest release on GitHub and
  shows its notes. A Windows installer install downloads the new installer,
  checks it against the release's `SHA256SUMS`, and runs it silently,
  reopening Limelight after; a pip or uv install is upgraded in place with
  the tool that installed it and offered a restart; the macOS and Linux
  bundles are pointed at the download. The About box now says which
  version this is and how it was installed.
- Each release publishes a `SHA256SUMS` file alongside its installers.

## [0.0.7] - 2026-09-14

### Added

- A figure can say how big it is drawn: `FigureSpec.size` takes a `width`
  in millimetres or percent of the column, as an image does, and an
  `aspect` (height over width). `add_line_figure(size=FigureSize(...))`.
- A figure's panels can be sized: `heightRatio` on an AxesSpec sets its
  share of the stack, and `frame` places it exactly, as matplotlib's
  `add_axes` does, for panels side by side or an inset. `Panel(height=...)`,
  `Panel(frame=...)`, and `panel_height=` / `panel_frame=` for the first
  panel on `add_line_figure`.

### Changed

- `AxesSpec.frame` is now optional, and honoured when given; the writer no
  longer emits a placeholder frame for every panel.

## [0.0.6] - 2026-09-14

### Fixed

- Ctrl+wheel zooms the story over a figure as well as over text; before, it
  only scrolled there. A figure in Explore mode keeps the wheel for its plot.

## [0.0.5] - 2026-09-14

### Added

- A package may be named `.ll` as well as `.limelight`: the open dialog,
  the installers' file associations and the desktop entry accept both.
- The status bar shows a large-series cache being built, with a progress
  bar, rather than leaving the app looking hung while it streams the source.

### Fixed

- Zooming into a large series with irregular x now reaches the raw samples.
  The sample range was located from the coarsest pyramid level, so a tight
  span still resolved to millions of samples; it is now located from the
  per-chunk bounds and made exact from the two boundary chunks.

## [0.0.4] - 2026-09-14

### Added

- A figure stacks any number of panels, not just two: `add_line_figure`
  takes `panels=[Panel(...), ...]` (`y2=` remains as the two-panel form),
  and the app and PDF size the figure from the panel count. Panels' x-axes
  are linked by their `shareGroup`, which was validated but never honoured.
- A time-series artist takes `color`, `fillColor` and `fillAlpha` for its
  envelope's edges and band.
- A badge in the corner of a large-series plot says whether it shows a
  min/max envelope or raw samples, and roughly how many samples each
  bucket folds.

### Changed

- A large-series envelope draws in one colour, opaque, where it used to
  take a colour-cycle step for each of its min line, max line and fill.
  Once zoomed in far enough that every point is a real sample it draws as a
  plain line rather than a collapsed envelope.

## [0.0.3] - 2026-09-11

### Added

- `LL desktop-entry` gives a pip or uv install on Linux what the native
  installers have: an applications-menu entry, a taskbar icon, and
  `.limelight` files that open with Limelight. `--remove` undoes it.

### Fixed

- The window icon was an SVG, which advertised no sizes, so the window
  carried no icon for the taskbar; it is now published at real sizes.

## [0.0.2] - 2026-09-11

### Added

- `verify` rejects a line drawn against a time axis whose source has no index
  to take its x values from, which used to crash the app instead.

### Changed

- The app hides a tab it has nothing for: a package without control
  parameters has no Parameters tab, and likewise Story, Figures and Data.
  The "ControlParameters" tab is now "Parameters".
- A project with no story set writes an empty story rather than a title
  page, so a package can be figures alone.
- The Help menu's first entry reads "Report an Issue..." and the button no
  longer shows a menu-indicator arrow.

### Fixed

- A package containing a figure without a caption failed to open in the app.
- `example00` declared a calendar axis over a source with no index and could
  not be opened; it now carries the daily calendar index it meant.

## [0.0.1] - 2026-09-11

First release on PyPI, as `limelight-app`.

### Added

- The `.limelight` package format: a folder or archive holding a Dhall
  manifest, CSV and HDF5 datasets, figure specs, image assets, and a Markdown
  story that walks a reader through the analysis. The language reference in
  `src/limelight/language-reference/` defines it.
- `limelight.writer`, the Python library that builds packages, and
  `limelight.reader`, which opens them without the app.
- The desktop app (`limelight-gui`): story, figures, datasets and control
  parameters, with PDF export of the story.
- `limelight-cli` with `summary`, `verify`, `json` and `pdf` subcommands, and
  `LL` as a short form of both commands.
- A built-in evaluator for the subset of Dhall that manifests use, so reading
  a package needs no `dhall-to-json`; the tool is only consulted for
  hand-written manifests that go beyond that subset.
- Native installers for Windows, macOS and Linux under `packaging/`, with
  `.limelight` file associations.
- `AxesDecoratorRect`, a shaded box bounded on both axes, written with
  `axes_action_add_rect_decorator`; bounds are dates on a calendar axis and
  numbers elsewhere.

[Unreleased]: https://github.com/mikehulluk/limelight/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/mikehulluk/limelight/compare/v0.0.29...v0.1.0
[0.0.29]: https://github.com/mikehulluk/limelight/compare/v0.0.28...v0.0.29
[0.0.28]: https://github.com/mikehulluk/limelight/compare/v0.0.27...v0.0.28
[0.0.27]: https://github.com/mikehulluk/limelight/compare/v0.0.26...v0.0.27
[0.0.26]: https://github.com/mikehulluk/limelight/compare/v0.0.25...v0.0.26
[0.0.25]: https://github.com/mikehulluk/limelight/compare/v0.0.24...v0.0.25
[0.0.24]: https://github.com/mikehulluk/limelight/compare/v0.0.23...v0.0.24
[0.0.23]: https://github.com/mikehulluk/limelight/compare/v0.0.22...v0.0.23
[0.0.22]: https://github.com/mikehulluk/limelight/compare/v0.0.21...v0.0.22
[0.0.21]: https://github.com/mikehulluk/limelight/compare/v0.0.20...v0.0.21
[0.0.20]: https://github.com/mikehulluk/limelight/compare/v0.0.19...v0.0.20
[0.0.19]: https://github.com/mikehulluk/limelight/compare/v0.0.18...v0.0.19
[0.0.18]: https://github.com/mikehulluk/limelight/compare/v0.0.17...v0.0.18
[0.0.17]: https://github.com/mikehulluk/limelight/compare/v0.0.16...v0.0.17
[0.0.16]: https://github.com/mikehulluk/limelight/compare/v0.0.15...v0.0.16
[0.0.15]: https://github.com/mikehulluk/limelight/compare/v0.0.14...v0.0.15
[0.0.14]: https://github.com/mikehulluk/limelight/compare/v0.0.13...v0.0.14
[0.0.13]: https://github.com/mikehulluk/limelight/compare/v0.0.12...v0.0.13
[0.0.12]: https://github.com/mikehulluk/limelight/compare/v0.0.11...v0.0.12
[0.0.11]: https://github.com/mikehulluk/limelight/compare/v0.0.10...v0.0.11
[0.0.10]: https://github.com/mikehulluk/limelight/compare/v0.0.9...v0.0.10
[0.0.9]: https://github.com/mikehulluk/limelight/compare/v0.0.8...v0.0.9
[0.0.8]: https://github.com/mikehulluk/limelight/compare/v0.0.7...v0.0.8
[0.0.7]: https://github.com/mikehulluk/limelight/compare/v0.0.6...v0.0.7
[0.0.6]: https://github.com/mikehulluk/limelight/compare/v0.0.5...v0.0.6
[0.0.5]: https://github.com/mikehulluk/limelight/compare/v0.0.4...v0.0.5
[0.0.4]: https://github.com/mikehulluk/limelight/compare/v0.0.3...v0.0.4
[0.0.3]: https://github.com/mikehulluk/limelight/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/mikehulluk/limelight/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/mikehulluk/limelight/releases/tag/v0.0.1
