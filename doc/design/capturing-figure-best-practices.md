# Best practices for incrementally-built CapturingFigure reports

This is guidance for structuring a report's figure-building scripts
(`build_figure_*.py`-style modules, as in `examples/example40_incremental/`)
so that they build quickly and incrementally - under a build tool's
one-step-per-output model (SCons, in this repo), and more fully once figure packages
(`.pfig`/`.pfigf`, see `incremental-building.md`) exist. Most of this applies
today, independent of `.pfig`; the last section is what changes once it
ships.

## The core contract: a pure builder

Every figure-building function should:

- take only plain data (arrays, scalars, paths) as arguments,
- return a configured `CapturingFigure` (and any `FigureView`s it defines),
- and **never receive or touch a `LimelightProject`.**

```python
def build_figure_scatter(temperature: np.ndarray, pressure: np.ndarray) -> CapturingFigure:
    ...
    return fig.configure(id="scatter", title=..., caption=..., ...)
```

The caller - without figure packages, the report's build script
(`build_report.py`); with `.pfig`, a thin per-figure
script that also calls `fig.write_pfig(...)` - decides if and when to add
the figure to a project. This isn't just tidiness: it's the precondition
for a figure ever being buildable, testable, or packageable on its own. A
function that reaches into a project to register itself can't become a
build step with one clean output, and can't be swapped for a `.pfig`
reader later without changing its signature.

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

Without figure packages, the caller (`build_report.py`) loads once and passes the same
in-memory values into every figure builder, so the CSV parse is a single
step. Once each figure is its own build step, each figure is also its
own process, and loading in each one would mean parsing the raw CSVs once
per figure. So the parse becomes its own rule: `build_data.py` reads the raw
sources once and writes an intermediate file (an HDF5 under `_build/data/`),
and every figure rule depends on that file and reads it - a cheap read, not
a re-parse. The figure modules still import loading *functions* from
`build_data.py`; what changes is that those functions read the intermediate
file rather than the raw sources. A shared HDF5 is also what lets figures
that plot the same series share one dataset (see "Sharing a dataset across
figures" below).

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

**With one rule per figure, this handshake no longer applies:** it relies
on object identity, which only works within one project-building process.
Instead, shared data becomes a **dataset**: the data rule writes it once
as an `.ssrec` (`write_dataset`), each figure script reads it
(`read_dataset`) and plots its columns, and the figure package records a
reference to it rather than a copy, for each artist whose columns all come
from one table of it. The report adds the dataset, then the figure packages.
(`dataset-packages.md` describes the dataset packages this replaced.) `examples/example01_lotka_volterra/` is the pattern: one
data rule writes each simulation once, and a rule per figure plots them.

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

**Once `.pfig` exists, stop calling `fig.savefig(...)` for this at all.**
`fig.write_pfig(path)` renders and embeds its own preview as part of writing
the package - there is exactly one place a preview gets rendered, with one
standard default resolution, not one `fig.savefig(..., dpi=110)` call per
figure script picking its own number. A shared helper naming preview files,
and every per-figure `savefig` call for this purpose, go away entirely; see `incremental-building.md`'s `FigureContext`
section for where that resolution default comes from and why a figure's
`FigureSize(aspect=...)` has nothing to do with it (it sizes the interactive
figure in the story, not the preview raster).

## Keep large series as large series

A plotted array at or past `LARGE_SERIES_POINTS` goes through the HDF5/
lightspeed path automatically; an explicit `ax.series(dataset, "column")` or
`large=True` forces it either way. Don't let something that should be a
large series get forced down the small `CapturingDataset`/CSV path (or vice
versa) - besides the runtime cost, line, scatter and stem artists read at
most 1,000,000 rows, and a large series lets a figure's data live in its own
file that a `.pfigf` folder can simply name instead of copying.

## Lines a control shows and hides

A dropdown that switches what a figure shows is a control parameter, and
lines that answer to it take `visible_when=`. Declare the parameter once, in
a module the figure scripts and the report both import, without a project:

```python
# signals.py
FILTER = ControlParameter.discrete(id="filter-design", label="Filter", options=[...], default="butterworth-8hz")
FILTER_FORM = FormSpec(controls=[FILTER.dropdown(label="Filter")])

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
| `datetime.date`s, `datetime64[D]`, a dataset package's `date` column | calendar days (`CalendarDay`) |
| `datetime64[M]` - e.g. `package["date"].astype("datetime64[M]")` | months (`monthOrdinal1970`) |
| `datetime`s, `datetime64[s]` ... `[ns]` | UTC instants |

One panel's x holds one kind; convert the others (`.astype("datetime64[D]")`).
A line drawn from a package against an x the script made - months from the
package's dates - still refers to the package for its y: only the x is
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

## Once `.pfig` exists: the shape each figure script takes

Without `.pfig`, a figure module exports a pure builder function, and
`build_report.py` is the only thing that calls it and adds the result to
a project. With `.pfig`, each figure module becomes runnable on its own:

```python
# build_figure_scatter.py
def build_figure_scatter(temperature, pressure) -> CapturingFigure: ...

def main() -> None:
    temperature, pressure = ...  # whatever this figure alone needs loaded
    fig = build_figure_scatter(temperature, pressure)
    fig.write_pfig("_build/figures/scatter.pfigf")

if __name__ == "__main__":
    main()
```

and `build_report.py` shrinks to gluing already-compiled figures and the
story markdown together:

```python
for path in figure_package_paths:
    project.add_figure_package(path)
project.set_story_markdown(..., base_dir=ROOT)
```

The pure-builder function itself doesn't change at all - this is purely
about what wraps it at the bottom of the file and what `build_report.py`
does with the result - which is why getting the pure-builder contract
right today is what makes the move to `.pfig` cheap later.
