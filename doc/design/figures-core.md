# The figures core: `figo`

Status: **built** (2026-12-19). The core is the `figo` package in the
lightspeed repository (`lightspeed/figo`), not a `limelight.figures`
subpackage as first proposed: the format is
`lightspeed/figo/doc/figo-format.md`, version 3 (headed `"figo": 3`), and
the decisions taken on it are that document's sections 15 and 16.

## 1. What figo is

`figo` holds the `.figo` format and nothing else: the data model (frozen
dataclasses: `FigurePackage`, `Figure`, `Panel`, the axis kinds, `Line`,
`Scatter`, `Stem`, `TimeSeries`, `Image`, the decorations, `Table`, `Map`,
the parameters, forms and views, `HeldDataset`, `ReferencedDataset`); the
codec (`loads`/`dumps`, every structural rule, errors naming the place);
`check(package, recordings)` against the data; and `write`/`open` for
packages. It depends on seriessource (recordings, `ss.axis_kind`,
`ss.is_color`) and the standard library, never on matplotlib, Qt, Typst or
limelight.

## 2. How limelight meets it

limelight has one figure model, figo's, end to end:

- **A project holds its figures as figo documents.** Each figure is
  `figures/<id>.json` in the package (`.limelight` zip or `.llf` folder),
  a figure package's document exactly as a `.figo`'s `spec.json` is: the
  figure, its views (one named after the figure when it has none) and the
  control parameters it uses. It refers to the datasets it draws by id
  (`ReferencedDataset`, with their `dataSha256`): the project's `datasets`
  hold the recordings. The manifest (`project.json`,
  `project-format.md`) names the documents in `figures`; it has no
  figure, view or parameter types of its own.
- **Reading:** `LimelightPackage.figures()` reads each document with
  `figo.loads`; `checked()` (`checks.check_figures`) runs `figo.check` on each against
  the project's datasets, and checks across figures that a view id and a
  parameter id each name one thing.
- **Drawing:** the runtime (`runtime.py`) keeps the `figo.FigurePackage`s; it
  is a `figo.mpl.Source`, and every renderer reads them through it:
  `figo.mpl.drawing.render_figure_view` (the one renderer the viewer, the
  preview and the PDF share, drawing artists with `figo.mpl.artists`),
  `pdf_export.py` and the app (`limelight.qt`). `figure_render.py` sets them in the
  document's type.
- **Writing:** the builders (`limelight.builders`: `Panel` and `Figure`,
  which take figo's artists, axes, tables, maps and forms as they are) and
  figo.mpl's `ViewBuilder`, decorations and `ControlParameter` each
  `build()` figo's model; capture (`figo.mpl`) makes the same model. A
  project (`limelight.project`) holds what they build from the moment a
  figure is added (`LimelightProject.figures` are `figo.Figure`s, `views`
  `figo.View`s, `control_parameters` figo's parameters), and writes each
  figure's document (`figure_document`) with `figo.dumps`, which checks it
  against the format.
- **Figure packages:** `figo.mpl.write.write_figo` writes the same document,
  listing the figure's own datasets as held, with `figo.write` and a
  preview drawn as `LL pdf` draws the figure; `add_figure_package` adds a
  package's figure, views and parameters to a project as they are, after
  `figo.open` and `figo.check`.

So what a project holds and what a package holds are the same thing:
nothing is converted between two descriptions of a figure.

`checks.py` imports neither matplotlib nor lightspeed;
`limelight/__init__.py` is lazy, so `import limelight.figure_package`
loads no matplotlib.
