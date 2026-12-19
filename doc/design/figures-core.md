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

limelight reads and writes figure packages only through pfig. Its own
figures are still the writer's classes rendered to the project's Dhall,
which the app evaluates into dicts and draws; between those and pfig there
are two converters, each in one place:

| Direction | Where | Used by |
|---|---|---|
| a figure's evaluated Dhall (dicts) to the pfig model | `pfig_adapter.to_pfig` | `write_figure_package` (then `pfig.write`), and `semantic.py`, which checks every figure of a project with `pfig.check` |
| the pfig model to the writer's classes | `figure_package.figure_from_pfig` | `add_figure_package` (after `pfig.open` and `pfig.check`) |

`figure_package.py` keeps what is limelight's: making the document from a
captured or built figure, drawing its preview, and adding a package to a
project. The old manifest, the spec encoding of the writer's classes, the
reference bookkeeping and the Dhall-fragment checks are gone, and so is
`package_io`'s spec encoding (`replacing`, `write_zip` and the rest of its
file handling stay, for projects). `semantic.py` imports neither
matplotlib nor lightspeed; `limelight/__init__.py` is lazy, so
`import limelight.figure_package` loads no matplotlib.

## 3. What is still a second structure

- **The renderers read the project's evaluated Dhall**, not the pfig
  model: `app.py`, `qt_app.py` (`_render_figure_view_to_matplotlib_figure`,
  the one renderer the viewer, the preview and the PDF share),
  `panel_render.py`, `pdf_export.py`, with `refs.py` telling artists apart
  by their fields. A figure package's figure reaches them as writer
  classes (`figure_from_pfig`) rendered to Dhall.
- **The writer's figure classes** (`writer.Panel`, the artists,
  `AxisDataType`, the axes actions as Dhall text) are what capture and the
  builders make, and render themselves as Dhall.

What a project can hold that a package cannot, refused when a package is
written: a list caption, artists a view adds (`AddData`), GeoJSON map
layers, a map without points, time-valued parameters, and a table naming
one table of a dataset of several. What a package can hold that a project
cannot keep, refused when it is added: artists of different kinds
interleaved (a project draws images, lines, scatters, stems, then time
series).

## 4. Next steps

1. The project names figures by file (`figures/<id>.json`, pfig's
   figure documents) instead of Dhall; the Dhall figure types leave
   `language-reference/`.
2. Capture and the builders make pfig model objects; the writer's figure
   classes and `figure_from_pfig` go.
3. The renderers read the model; `pfig_adapter`, `refs.py` and the
   field-presence helpers go.
