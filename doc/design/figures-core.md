# The figures core: `pfig`

Status: **built** (2026-12-19). The core is the `pfig` package in the
lightspeed repository (`lightspeed/pfig`), not a `limelight.figures`
subpackage as first proposed: the format is
`lightspeed/pfig/doc/pfig-format.md`, version 3 (headed `"pfig": 3`), and
the decisions taken on it are that document's sections 15 and 16.

## 1. What pfig is

`pfig` holds the `.pfig` format and nothing else: the data model (frozen
dataclasses: `FigurePackage`, `Figure`, `Panel`, the axis kinds, `Line`,
`Scatter`, `Stem`, `TimeSeries`, `Image`, the decorations, `Table`, `Map`,
the parameters, forms and views, `HeldDataset`, `ReferencedDataset`); the
codec (`loads`/`dumps`, every structural rule, errors naming the place);
`check(package, recordings)` against the data; and `write`/`open` for
packages. It depends on seriessource (recordings, `ss.axis_kind`,
`ss.is_color`) and the standard library, never on matplotlib, Qt, Typst or
limelight.

## 2. How limelight meets it

limelight has one figure model, pfig's, end to end:

- **A project holds its figures as pfig documents.** Each figure is
  `figures/<id>.json` in the package (`.limelight` zip or `.llf` folder),
  a figure package's document exactly as a `.pfig`'s `spec.json` is: the
  figure, its views (one named after the figure when it has none) and the
  control parameters it uses. It refers to the datasets it draws by id
  (`ReferencedDataset`, with their `dataSha256`): the project's `datasets`
  hold the recordings. The manifest (`project.json`,
  `project-format.md`) names the documents in `figures`; it has no
  figure, view or parameter types of its own.
- **Reading:** `LimelightPackage.figures()` reads each document with
  `pfig.loads`; `checked()` (`checks.check_figures`) runs `pfig.check` on each against
  the project's datasets, and checks across figures that a view id and a
  parameter id each name one thing.
- **Drawing:** the runtime (`runtime.py`) keeps the `pfig.FigurePackage`s; it
  is a `pfig.mpl.Source`, and every renderer reads them through it:
  `pfig.mpl.drawing.render_figure_view` (the one renderer the viewer, the
  preview and the PDF share, drawing artists with `pfig.mpl.artists`),
  `pdf_export.py` and the app (`limelight.qt`). `figure_render.py` sets them in the
  document's type.
- **Writing:** the builders (`limelight.builders`: `Panel` and `Figure`,
  which take pfig's artists, axes, tables, maps and forms as they are) and
  pfig.mpl's `ViewBuilder`, decorations and `ControlParameter` each
  `build()` pfig's model; capture (`pfig.mpl`) makes the same model. A
  project (`limelight.project`) holds what they build from the moment a
  figure is added (`LimelightProject.figures` are `pfig.Figure`s, `views`
  `pfig.View`s, `control_parameters` pfig's parameters), and writes each
  figure's document (`figure_document`) with `pfig.dumps`, which checks it
  against the format.
- **Figure packages:** `pfig.mpl.write.write_pfig` writes the same document,
  listing the figure's own datasets as held, with `pfig.write` and a
  preview drawn as `LL pdf` draws the figure; `add_figure_package` adds a
  package's figure, views and parameters to a project as they are, after
  `pfig.open` and `pfig.check`.

So what a project holds and what a package holds are the same thing:
nothing is converted between two descriptions of a figure.

`checks.py` imports neither matplotlib nor lightspeed;
`limelight/__init__.py` is lazy, so `import limelight.figure_package`
loads no matplotlib.
