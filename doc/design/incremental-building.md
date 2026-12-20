# Incremental building

Status: **built.** A report with several data-driven figures is built a step
at a time: the data once, each figure as its own figure package, then the
report, which gathers them. This records how, and why. Datasets are
seriessource recordings (`.ssrec`, `~/dev/lightspeed/doc/seriessource.md`
§15) and figure packages are pfig's (`.pfig`,
`lightspeed/pfig/doc/pfig-format.md`). The README's "Building a report with
SCons" is the short version; `capturing-figure-best-practices.md` is how to
write a figure's script.

An earlier form of this design had `.local` packages naming files on the
building machine, and dataset packages (`.llds`); both are gone, replaced by
seriessource recordings, which name their files and check them block by
block wherever they are. git keeps that history.

## The problem

Built as one script, a report loads its data, builds every figure and writes
the package, all again on every change. Two things make that worse as a
report grows:

- **Nothing to skip.** With every figure made in one process, a build tool
  has no file per figure, so it cannot rebuild one figure and leave the
  rest.
- **Data copied each time.** Every build encodes every figure's data again,
  even where nothing changed.

So each figure compiles once into a file of its own, the report's step
gathers those files cheaply, and the data is written once and referred to.

## The steps

| Step | Writes | Reads |
|---|---|---|
| data | `_build/data/<id>.ssrec` (`write_dataset`), with its files | the raw sources |
| figure | `_build/figures/<id>.pfig` (`fig.write_pfig`) | the datasets it plots (`read_dataset`) |
| report | `<name>.limelight` (`project.write`) | the datasets, the figure packages, the story |
| proof | `<name>.pdf` (`LL pdf`) | the report |

Each is a script given the path to write. `limelight.build.step(__file__)`
moves to the script's folder, so the paths it names, and the paths its
recordings record, are relative to that folder, and returns the path:

```python
out = step(__file__)
...
fig.write_pfig(out)
```

A writer replaces what is at its path, and only once it has written the
whole of it (`package_io.replacing`), so a failed step leaves the last good
file in place.

## Figure packages

A figure package is one figure, compiled: pfig's document (the figure, its
views and the control parameters it uses), the data of its own datasets, and
a preview. `project.add_figure_package(path)` adds the figure with its views
and parameters, without matplotlib and without running the figure's script
again.

- **Shared data is referred to, not copied.** A figure that plots a dataset
  another step wrote (`read_dataset`) records it by id and `dataSha256`. The
  report adds the dataset once (`project.add_dataset`), before the packages
  that plot it, and adding a package checks its figure against it
  (`pfig.check`). A figure's own data (a `CapturingDataset`, a
  `csv_dataset` given to a `Figure`) travels in its package.
- **Views travel with the figure**, and the story places them by id,
  `@figure(view-id)`; a figure with no views has one named after it. A view
  the report adds itself is `project.add_view(ViewBuilder(figure_id,
  "id")...)`. Writing, `LL verify` and opening refuse a story that places a
  view the report does not have, by one check (`checks.check_package`).
- **Parameters travel too.** A parameter is declared once, in a module the
  figure scripts and the report both import; adding a package adds its
  parameters, and refuses a different parameter under an id already taken.
- **The preview is a draft.** `write_pfig` draws a preview into the package,
  stamped DRAFT, so a `.pfig` can be looked at without Limelight; nothing
  reads it back. The report draws its figures from their documents and
  data, as `LL pdf` and the app do, and `add_figure_package` does not carry
  the preview into the report.

### `FigureContext`: a preview before there is a project

A figure script usually has no project in hand: that is the point of the
split. Its preview is drawn in a `FigureContext`: the page it will sit on
(A4 by default), the typography, the preview's dpi (150) and whether to
stamp it DRAFT (always, unless `dataclasses.replace(context,
draft_watermark=False)` says otherwise):

```python
fig.write_pfig(out, preview=FigureContext(page=PAGE, typography=TYPE).preview())
```

It is plain data, so a report that wants its previews to match its page
declares one in a module every figure script imports. A figure's `size`
(`pfig.Size(width=..., aspect=...)`) is separate: it is how the figure is
drawn in the story, not the preview.

## Bundles

A report written as a folder (`.llf`) names the files its datasets name
where they are: an HDF5 file a data step wrote, say, read with
`confine="checked"`, so nothing outside the folder is read unless its blocks
match. A `.limelight` zip holds a copy of every file. `LL bundle name.llf`
copies them in, each only up to the extent its dataset checks, and writes
`name.limelight`. Only `LL bundle` takes `--overwrite`: its output is a
reader's copy, made by hand, where the build's writers replace what their
own step made.

## SCons

The examples are built with SCons, through `limelight.scons`, which a report
in another repository uses the same way:

```python
import limelight.scons

env = Environment(ENV=dict(os.environ))
limelight.scons.generate(env, out="#_build/examples")
env.SConscript("examples/example40_incremental/SConscript", exports="env")
```

It gives the environment four steps:

- `env.Data(script, datasets, sources)`: the data step, writing
  `_build/data/<id>.ssrec` for each dataset (and its `.csv`, unless
  `csv=False`); returns each `.ssrec` by id.
- `env.Step(script, targets, sources)`: any other step, the script given its
  first target.
- `env.Scan(template, dataset)`: a seriessource template scanned into
  `_build/data/<dataset>.ssrec`. Its files are found by a glob SCons cannot
  see, so it runs every build; what uses it rebuilds only when the scan
  comes out different.
- `env.Report(name, sources)`: `build_report.py`, writing
  `<out>/<name>.limelight`, and its proof PDF.

`examples/example40_incremental/SConscript` is the shape:

```python
readings = env.Data("build_data.py", ["readings"], ["common.py", "raw/readings.csv"], csv=False,
                    also=["_build/data/series.h5"])["readings"]
trace = env.Step("build_figure_trace.py", "_build/figures/trace.pfig", ["common.py", readings])
scatter = env.Step("build_figure_scatter.py", "_build/figures/scatter.pfig", ["common.py", readings])
env.Report("example40-incremental", ["common.py", "story.md", readings, trace, scatter])
```

SCons compares contents, so a step reruns only when what it reads has
changed bytes: a figure script edited without changing what it draws reruns
that step alone, and the report only if the package came out different.
Every step also depends on the installed limelight, seriessource, pfig and
lightspeed (and `uv.lock`), so changing any of them rebuilds the report.
Every output is a file, never a folder, since a build tool tracks files.

## Not built

- **`LL preview-figures`**, a quick look at a report's figures from their
  packages' previews, before the report is assembled. It would never feed
  `LL pdf` or the app, which draw from the figures' documents and data.

## Build-system principles

What any incremental build has to get right, whichever tool runs it:

1. **One step, one declared output.** No file a step writes but does not
   declare.
2. **Pure, deterministic steps.** The same inputs give the same bytes (see
   `capturing-figure-best-practices.md`, "Determinism").
3. **Write expensive things once.** The data is written by one step and
   referred to by the others.
4. **No monolithic step.** A report whose figures all build in one step
   rebuilds all of them for any change.
5. **The build owns its outputs.** Nothing under `_build/` is edited by
   hand.
