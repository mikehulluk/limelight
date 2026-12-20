# Best practices for incrementally-built CapturingFigure reports

This is guidance for structuring a report's figure-building scripts
(`build_figure_*.py`-style modules, as in `examples/example40_incremental/`)
so that they build quickly and incrementally, a step per figure package
(`.pfig`), under a build tool's one-step-per-output model (SCons, in this
repo; see `incremental-building.md`).

## The core contract: a pure builder

Every figure-building function should:

- take only plain data (arrays, scalars, paths) as arguments,
- return a configured `CapturingFigure`, with the views it defines (`fig.view("id")`),
- and **never receive or touch a `LimelightProject`.**

```python
def build_figure_scatter(temperature: np.ndarray, pressure: np.ndarray) -> CapturingFigure:
    ...
    return fig.configure(id="scatter", title=..., caption=..., ...)
```

The caller - a thin per-figure script that writes it (`fig.write_pfig(out)`),
or a report written in one script - decides what to do with the figure.
This isn't just tidiness: it's the precondition for a figure being
buildable, testable, or packageable on its own. A function that reaches into
a project to register itself can't become a build step with one clean
output.

## Load expensive data once; share it as plain values

Factor the actual parsing/loading - the part that's expensive and shared
across figures - into one small module (`build_data.py` in
`examples/example40_incremental/`), and have each figure module import *functions and constants*
from it, not re-run the load itself:

```python
# build_data.py
def load_readings() -> tuple[np.ndarray, np.ndarray]: ...
def warm_spells(minutes, temperature) -> list[...]: ...

# build_figure_scatter.py
import build_data
def build_figure_scatter(temperature, pressure) -> CapturingFigure: ...
```

Each figure is its own build step, so its own process, and loading in each
one would mean parsing the raw sources once per figure. So the parse is its
own step: `build_data.py` reads the raw sources once and writes a dataset
(`write_dataset`, an `.ssrec` under `_build/data/`, with an HDF5 file beside
it for a large one), and every figure step depends on that dataset and
reads it (`read_dataset`) - a cheap read, not a re-parse. A shared dataset
is also what lets figures that plot the same series share their data (see
"Sharing a dataset across figures" below).

## One figure, one file - once there's more than a couple

Below two or three figures, one module is fine. Past that, split - one file
per figure, each with a clearly-named `build_figure_<id>_...()` function,
mirroring the figure's own id. `examples/example40_incremental/`'s
`build_figure_trace.py` and `build_figure_scatter.py` are the pattern: thin,
each importing what the figures share (`common.py`) and reading the parsed
data, each independently readable.

The only reason to keep more than one figure's builder in one file is if
splitting would mean duplicating non-trivial shared computation that
*isn't* already factored into `build_data.py` - and even then, the fix is
usually to factor that computation out, not to keep the figures together.

## Sharing a dataset across figures

Some figures must dedupe the exact same plotted arrays rather than each
capturing a copy - say two figures that both plot the same two columns and
need to end up pointing at one dataset, not two. The rule:

- the **caller** owns the shared `CapturingDataset` and passes the exact
  same array objects (not copies) into both figures' `mpl_subplots(...,
  dataset=...)` calls - deduping is by Python object identity, not by
  value;
- whichever figure gets added to the project first decides the shared
  `dataset_id` for both (see `project.add_figure(fig)` for the exact
  mechanics);
- the two figures still don't need a reference to each other, only to the
  same `CapturingDataset` object.

**With one step per figure, this handshake does not apply:** it relies
on object identity, which only works within one project-building process.
Instead, shared data becomes a **dataset**: the data rule writes it once
as an `.ssrec` (`write_dataset`), each figure script reads it
(`read_dataset`) and plots its columns, and the figure package records a
reference to it rather than a copy, for each artist whose columns all come
from one table of it. The report adds the dataset, then the figure packages.
`examples/example01_lotka_volterra/` is the pattern: one data step writes
each simulation once, and a step per figure plots them.

## Dev-preview images are a convenience, never a requirement

`fig.savefig(path)` inside a builder is for *looking at the figure while
developing it* - nothing about the packaged, interactive figure depends on
it. `CapturingFigure.savefig()` is a thin wrapper over the underlying
matplotlib `Figure.savefig()`; `project.add_figure(...)` builds the
interactive figure entirely from the calls `CapturingAxes` recorded while
plotting, never from the raster. Don't let preview-writing logic become
load-bearing, and don't block on it - a build that can't write a preview
(no write access to a scratch directory, say) should never be the reason a
report fails to build.

**In a figure step, don't call `fig.savefig(...)` for this at all.**
`fig.write_pfig(path)` renders and embeds its own preview as part of writing
the package - there is exactly one place a preview gets rendered, with one
standard default resolution, not one `fig.savefig(..., dpi=110)` call per
figure script picking its own number. A shared helper naming preview files,
and every per-figure `savefig` call for this purpose, go away entirely; see `incremental-building.md`'s `FigureContext`
section for where that resolution default comes from and why a figure's
`pfig.Size(aspect=...)` has nothing to do with it (it sizes the figure in
the story, not the preview raster).

## Keep large series as large series

A plotted array at or past `LARGE_SERIES_POINTS` goes through the HDF5/
lightspeed path automatically; an explicit `ax.series(dataset, "column")` or
`large=True` forces it either way. Don't let something that should be a
large series get forced down the small `CapturingDataset`/CSV path (or vice
versa) - besides the runtime cost, line, scatter and stem artists read at
most 1,000,000 rows, and a large series lets a figure's data live in its own
file, which a report written as a folder (`.llf`) names where it is instead
of copying.

## Lines a control shows and hides

A dropdown that switches what a figure shows is a control parameter, and
lines that answer to it take `visible_when=`. Declare the parameter once, in
a module the figure scripts and the report both import, without a project:

```python
# signals.py
FILTER = ControlParameter.discrete(id="filter-design", label="Filter", options=[...], default="butterworth-8hz")
FILTER_FORM = pfig.Form(controls=[FILTER.dropdown(label="Filter")])

# build_figure_filtered_output.py
for config in FILTERS:
    ax.plot(time, signal[f"output-{config.id}"], label=config.label, visible_when=FILTER.when(config.id))
fig.configure(id="filtered-output", title="...", forms=[FILTER_FORM])
```

`plot`, `scatter`, `stem` and `series` take it. The preview draws what the
figure first shows: a call whose value is not the parameter's starting one
draws hidden and out of the legend. The figure package carries the
parameters its figure uses, and `add_figure_package` adds them to the
report, so the report does not declare them again; it refuses a different
parameter under the same id. A control made with `parameter.dropdown()` or
`parameter.slider()` brings its parameter the same way, so a slider no
`visible_when=` names needs nothing more.

## Dates on x

What the dates resolve to picks the axis:

| Plotted on x | Axis |
|---|---|
| `datetime.date`s, `datetime64[D]`, a dataset's `date` column | calendar days (`pfig.TimeAxis(calendar="day")`) |
| `datetime64[M]` - e.g. `dataset["date"].astype("datetime64[M]")` | months (`calendar="month"`) |
| `datetime`s, `datetime64[s]` ... `[ns]` | UTC instants |

One panel's x holds one kind; convert the others (`.astype("datetime64[D]")`).
A line drawn from a dataset against an x the script made - months from the
dataset's dates - still refers to the dataset for its y: only the x is
captured. `set_xlim`, `axvline` and `axvspan` take dates on any of the three.

## Determinism

Same inputs, byte-identical spec and data, every time. Concretely:

- no wall-clock timestamps, hostnames, or other build-environment details
  inside a figure's spec, caption, or data;
- stable ordering - don't rely on dict/set iteration order producing a
  particular column or panel order if it isn't already guaranteed by how
  the dict was built;
- if a builder ever needs randomness (jitter, sampling), seed it explicitly;
- no embedded file metadata: matplotlib writes a creation date into SVG and
  PDF output and its version into PNG by default. `write_pfig` strips this
  from the previews it renders (`savefig(..., metadata=...)` with those
  keys set to `None`); anything else a builder writes with `savefig` should
  do the same.

This matters more here than it would for a one-off script: any caching -
SCons's content hashes, a `.pfig`'s own content hash -
is only as good as the assumption that identical inputs really do produce
identical output. A nondeterministic builder quietly breaks that and causes
either spurious rebuilds or, worse, stale caches that look fine.

## The shape each figure script takes

A figure module exports its pure builder, and runs on its own as a build
step:

```python
# build_figure_scatter.py
from limelight import CapturingFigure, read_dataset
from limelight.build import step


def build_figure_scatter(temperature, pressure) -> CapturingFigure: ...


def main() -> None:
    out = step(__file__)
    readings = read_dataset("_build/data/readings.ssrec")
    fig = build_figure_scatter(readings["temperature"], readings["pressure"])
    print(fig.write_pfig(out))


if __name__ == "__main__":
    main()
```

and `build_report.py` glues the compiled figures and the story together:

```python
out = step(__file__)
project.add_dataset("_build/data/readings.ssrec")
for path in figure_package_paths:
    project.add_figure_package(path)
project.set_story_markdown_file("story.md")
project.write(out)
```

The pure builder is the same function a report written in one script
would call and add with `project.add_figure(fig)`: only what wraps it
differs.
