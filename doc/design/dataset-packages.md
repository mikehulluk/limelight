# Design: dataset packages (`.llds` / `.lldsf` / `.lldsf.local`)

> **Superseded** by `~/dev/lightspeed/doc/seriessource.md` §15: datasets are
> seriessource recordings (`.ssrec`). Kept for its history; what it says of
> dataset packages, their names and their manifests no longer holds.

**Status: implemented, 2026-12-03.** Replaces the dedupe TODO
(`figure-package-dataset-dedupe.md`, now deleted): figures share a dataset by
referring to one dataset package, rather than by each carrying a copy that
`add_figure_package` matches up afterwards. Where the implementation differs
from the design below, "As built" at the end says so.

> **seriessource (2026-12-18).** A dataset package will hold one
> `RecordingSpec` and its files. Its `contentSha256` and `dataSha256` become
> the spec's, which leave out the dataset id; CSV datasets may be
> `.lldsf.local` too; v1 packages are refused, not migrated. The design is in
> lightspeed's `doc/seriessource.md`; section 15 lists every limelight change
> and every example's. Being built on lightspeed's `seriessource-design`
> branch; limelight changes at its step 6.

## The problem

A figure package (`incremental-building.md`) carries the data its figure
plots. That is right for data private to one figure, and wrong for data
several figures share: two figures plotting one simulation each carry a copy,
under the same dataset id, and `add_figure_package` refuses the second. A
report that also declares the dataset itself - for a table, or for its labels,
units and provenance - collides with both.

Matching copies up afterwards (the dedupe TODO) does not work well. Two
figures plotting different columns of one dataset carry different CSVs, so
whole-file hashes do not match; matching column by column works, but makes
the result depend on which package comes first, and the dataset's labels,
units, index and provenance live in neither copy.

The data has an owner: the step that produced it. So that step writes it,
once, as a package of its own, and everything else refers to it.

## What a dataset package is

One dataset, compiled: the dataset half of a figure package, standing alone.

| | bundled | local |
|---|---|---|
| dataset, folder | `.lldsf` | `.lldsf.local` |
| dataset, zip | `.llds` | *(doesn't exist)* |

The same pattern as the other suffixes (`incremental-building.md`,
"Suffixes"): a bare suffix is a zip, `f` the folder form, `f.local` the
folder that may name an HDF5 file on this computer rather than hold it.

It holds:

- `manifest.json` - the format and its version, the dataset's id, each data
  file it holds with its SHA-256 and size, any local file it names with its
  path, SHA-256 and size, and two digests (see "Identity" below):
  `contentSha256` and `dataSha256`.
- `spec.json` - the dataset's definition, encoded as a figure package's spec
  is (each object tagged with its class; only the writer's data classes read
  back): a `Dataset` (CSV) or `HdfDataset` - its schema, labels and units,
  index, provenance and signatures.
- the data, at the dataset's `path`: the CSV as the writer encodes it, or the
  HDF5 file verbatim (stored, not compressed, in a zip), or for a
  `.lldsf.local` nothing but the local reference.

**One dataset per package.** One package is one build output; a step
producing several datasets writes several packages.

Reading one checks it as a figure package is checked: every file's size and
SHA-256, member paths that stay inside it, the local-path rules
(`incremental-building.md`, "Local-path rules"), only the writer's classes in
its spec, and no Dhall imports in its index. The container, checking and
local-file code is shared with figure packages, moved out of
`figure_package.py` into one module both use, not duplicated.

### Which datasets, in which forms

- **CSV.** `.llds` or `.lldsf`. There is no file to point at, so a CSV
  dataset written to a `.lldsf.local` name is refused.
- **HDF5, bundled.** `.llds` or `.lldsf`, holding the file.
- **HDF5, local.** `.lldsf.local`, naming the file. Its path is relative to
  the package's parent folder (or absolute), and is rebased when the package
  is added to a project, as a figure package's local paths are. `LL bundle`
  takes it to its `.lldsf` or `.llds`.
- **HDF5, remote** (`url=` or `remote=`). Any form: the package holds the
  spec alone - the URL, SHA-256 and size - as a project does.

### Identity

Two digests, for two purposes:

- `contentSha256` - over `spec.json` and every data file's digest: the
  package's own identity. Adding the same package twice is a no-op because
  this matches; it changes with any edit, a provenance string included.
- `dataSha256` - over what a figure plotted from the dataset depends on: the
  dataset's id, its index, each column's name and data type, and the data
  files' digests. Not the title, labels, units, description, provenance or
  signatures: a captured figure takes its axis labels from matplotlib, not
  from the schema, so a corrected provenance string must not make every
  figure built against the dataset stale.

Both are full SHA-256 digests.

## Writing one

A dataset is made without a project - `csv_dataset(...)`, new, beside the
existing `hdf_dataset(...)` - and written:

```python
# build_data.py: the data rule
simulation = csv_dataset(
    id="population-simulation",
    arrays={"time": array(times, label="Time", unit="cycles"), "prey": ..., "predator": ...},
    index=Index.irregular_index_array(coordinate_array="time", unit="cycles"),
    provenance=SourceProvenance(...),
)
write_dataset_package(simulation, "_build/data/population-simulation.lldsf")
```

A dataset is made with `csv_dataset(...)` or `hdf_dataset(...)`, without a
project, and added with `project.add_dataset(...)`. Signing stays where it is: `csv_dataset(...,
signers=)` and `hdf_dataset(..., signers=)`. Signatures are Ed25519, which is
deterministic, so a signed dataset still writes the same bytes every time.

Writing the same dataset twice writes the same bytes (sorted JSON keys, fixed
zip entry times). That keeps both digests stable - a rebuilt dataset that
did not change is not reported stale - and lets a build tool that compares
contents stop there: under SCons, which the examples use, a step whose
package comes out byte-identical rebuilds nothing after it. Snakemake, which
they used first, cannot: it plans a run's jobs before running any, so once a
dataset's rule reruns, every rule that depends on it reruns too (checked with
Snakemake 9.27.2, for file and directory outputs alike). That is one reason
the examples moved to SCons.

### Lossless CSV floats (a first step of its own)

Today a CSV double is written with 12 significant digits (`_format_csv_value`
uses `_dhall_float`, `format(value, ".12g")`), so a value read back from a
CSV is not the value written - a large counter or a long timestamp silently
loses digits, in every project, not only in dataset packages. A dataset
package makes this visible: a column read back from it would not be the array
the data step computed.

So, first and separately, CSV doubles are written as `repr(float)` - the
shortest string that reads back to the same double. Dhall's own float
literals keep their format. This changes every project's CSV bytes, and so
their fingerprints, once; it gets its own commit and CHANGELOG line.
Non-finite values are still refused: a missing value is a null.

## Plotting from one

```python
# build_figure_populations.py: one rule per figure
simulation = read_dataset_package("_build/data/population-simulation.lldsf")
fig, ax = mpl_subplots()
ax.plot(simulation["time"], simulation["prey"], label="Prey")
ax.plot(simulation["time"], simulation["predator"], label="Predator")
fig.configure(id="populations-over-time", title="Populations over time")
fig.write_pfig("_build/figures/populations-over-time.pfigf")
```

`simulation[column]` is the column as a numpy array, read from the package
with the type its schema gives, read-only, and the same object every time it
is asked for. The package keeps every array it has handed out alive, so an
array's `id()` cannot be reused for another object while the package is
open; that is what lets capture recognise the array.

### How capture binds an artist

Today a figure has one `CapturingDataset`, and every artist's `data` is that
dataset's id, settled when the figure is added. Binding an artist to a
dataset package's columns is new work in capture, and the largest part of
this design. The rules:

- **An artist binds to a package when every column it uses comes from that
  package.** Its `data` is the package's dataset id, its columns the package's
  column names, and nothing is copied. A scatter's `c=` and `s=` count:
  `colorBy` and `sizeBy` name columns of the artist's own dataset, so they
  must come from the same package as its y.
- **A line may take x from a second package** through `x_data`, which
  `LineArtist` already has; anything else mixed - y from a package and `c=`
  computed in the script, say - is **copied whole** into the figure's own
  embedded dataset, as today, with a warning naming the columns.
- **An array that came from no package** - computed in the script,
  including a slice or arithmetic on a package column (`ds["prey"][100:]`,
  `ds["prey"] * 2`) - is captured as today. If its values equal (or are a
  slice of) a package column, the existing similar-column warning says so and
  suggests plotting the column itself with `xlim` or a view.
- **Dates.** A datetime column is captured today by converting it to date
  numbers, which is a new array. For a package column the conversion keeps
  the binding: the artist refers to the package's datetime column, and the
  date numbers are only for drawing the preview.
- **Large columns.** A package column is never taken down `ax.plot`'s large
  series path (200,000 points or more, `LARGE_SERIES_POINTS`), which would
  write an HDF5 copy into the figure package. It is drawn from the package's
  own data. A CSV dataset that large is better written as HDF5: writing one
  warns.
- **A regular index.** A dataset whose index has no coordinate column
  (`Index.regular_time`, `Index.regular_calendar`) has no x to hand out:
  `ax.plot(ds["revenue"])` binds x to the dataset's index (the artist's empty
  `x`), not to an invented `0, 1, 2, ...` column.
- **HDF5.** `simulation.source` is the dataset's `HdfDataset`, plotted with
  `ax.series(simulation.source, "column")` as any declared source is; the
  figure refers to the package, as for a column. An HDF5 dataset is only ever
  drawn as a large series, so `ax.plot(simulation["column"])` on one is
  refused with that hint. `simulation[column]` reads a whole column into
  memory, for modest data (statistics, say).
- **`name=` and `x_name=`** on a package column are refused: the column's
  name is the package's.

One figure may plot from several dataset packages, and from its own data too.

## What a figure package records

A figure that plotted from a dataset package records a **reference** in its
`manifest.json`: the dataset's id, its `dataSha256`, and the columns its
artists use. It holds none of that dataset's data. (Figure packages are not
yet released, so this extends format version 1 rather than starting
version 2.)

A reference is not tied to this computer - like a remote URL, it means the
same thing anywhere - so it is allowed in every form of figure package, zips
included. "A zip is fully bundled" still holds for local files.

A figure package with references cannot be opened on its own: its
`preview.png` can be shown, but rendering or reading the figure needs the
dataset packages it names. `read_figure_package(path, datasets=[...])` takes
them; without them, reading lists the references and the figure is reported
as needing them, not as broken. Anything that opens figure packages alone
(a future `LL preview-figures`) does the same.

## Assembling a report

The report adds its dataset packages explicitly, before the figures that use
them:

```python
# build_report.py
project.add_dataset_package("_build/data/population-simulation.lldsf")
project.add_figure_package("_build/figures/populations-over-time.pfigf")
project.add_figure_package("_build/figures/phase-plot.pfigf")
```

- `add_dataset_package(path)` registers the dataset (its data copied in when
  the project is written, or carried as a local reference), remembering both
  digests. Adding a package with the same `contentSha256` again is a no-op;
  another dataset under the same id - a different package, or one declared
  with `add_dataset` - is an error.
- `add_figure_package(path)` checks each reference: the project must have a
  dataset of that id from a package with that `dataSha256`, and every column
  the reference lists must be in its schema. If the dataset is missing, the
  error names it and says to add its package first; if the digest differs,
  the error says the figure was built against other data than the report
  has, and that one of the two is stale.
- Adding a figure before its datasets is therefore an error, not a different
  result: given the same packages, the project comes out the same whatever
  order succeeds.
- Tables (`TableViewSpec`), story views and figures added directly all name
  the dataset by its id, so they read the very dataset the packaged figures
  do.

Explicit rather than automatic: the figure package could record where its
dataset packages were and add them itself, but then datasets would be
declared in two places (the figure scripts and the report), and the report's
build rule would have inputs it does not name.

## The build

Each step is a script with declared inputs and outputs (the examples use
SCons; see `examples/example01_lotka_volterra/SConscript`):

```python
data = env.Step("build_data.py", ["_build/data/population-simulation.llds"], ["model.py"])
populations = env.Step(
    "build_figure_populations.py", "_build/figures/populations-over-time.pfig", ["model.py", data]
)
env.Report("example01-lotka-volterra", ["story.md", data, populations])
```

Changing one figure's script rebuilds that figure and the report. A dataset
that is rebuilt but comes out the same bytes rebuilds nothing after it: SCons
compares contents (see "Writing one").

## What this changes

- `figure-package-dataset-dedupe.md` is deleted: this replaces it (done).
- `capturing-figure-best-practices.md`, "Sharing a dataset across figures",
  says: shared data is a dataset package the data rule writes (done).
- `add_figure_package`'s refusal of a dataset id the project already has
  stays, for embedded data, and its message points here (done).
- `mpl_capture`'s binding to a project's declared dataset (`dataset_id=` with
  matching column names) stays for figures added directly; with dataset
  packages it is not needed, and example 01 no longer uses it.

## Order of work

1. Lossless CSV floats (`repr`), its own commit.
2. `csv_dataset(...)`; `add_csv_dataset` built on it.
3. The shared package module, moved out of `figure_package.py`.
4. Dataset packages: write, read, check, `add_dataset_package`, `LL bundle`
   of a `.lldsf.local`.
5. Capture binding (the rules above) and references in figure packages;
   `add_figure_package`'s checks.
6. Splitting examples 01, 02, 30 and 31 per figure, then a top-level
   build of every example (Snakemake first, now SCons: the `SConstruct` at
   the repository's root).

## Settled

- Suffixes `.llds` / `.lldsf` / `.lldsf.local`; `.lldsf.local` for HDF5
  only.
- One dataset per package; `contentSha256` is its identity, `dataSha256`
  what a figure's reference checks. Full SHA-256 for both.
- The report adds dataset packages explicitly, before their figures.
- `csv_dataset(...)`, a CSV dataset made without a project; signing stays
  on the source constructors.
- CSV doubles written losslessly, first.

## Open

- **A changed id.** Renaming a dataset is a new package; a figure built
  against the old one fails with the missing-dataset error until it is
  rebuilt, which the build does anyway since the dataset package is its
  input.

## As built

What the implementation settled that the design above did not, or does
differently:

- **Modules.** `package_io.py` holds what both package kinds share (spec
  encoding, containers, held and local data, checks, deterministic writing);
  `figure_package.py` and `dataset_package.py` are built on it. Both
  `FigurePackageError` and `DatasetPackageError` are `PackageError`s.
- **Dicts in a spec keep their order.** A spec's dicts were written as JSON
  objects, and the JSON is written with sorted keys, so a dataset's columns
  came back in alphabetical order instead of its CSV's. A dict is now written
  as a list of `[key, value]` pairs. This fixed the same bug in figure
  packages (unreleased, so no format version change).
- **`add_csv_dataset` refuses a taken id.** It is now `csv_dataset(...)`
  added with `add_dataset`, which refuses a second dataset under an id
  already in the project; before, it wrote a project with two.
- **Reading a figure package does not take its datasets.** The design's
  `read_figure_package(path, datasets=[...])` is not needed yet: reading lists
  the references (`FigurePackage.references`), and nothing renders a figure
  package on its own. It comes with `LL preview-figures`, if that is built.
- **Which calls bind.** `plot`, `scatter`, `stem` and `series` refer to a
  package; any other call given a package's column (`fill_between`, `bar`,
  ...) copies it, and the copy warning says so.
- **Artist ids.** An artist bound to a package's column has the usual
  default id (`<column>-line`, `-points`, `-stem`) unless another artist of
  the figure already has it - two packages each with a `prey` column, say -
  when it is `<dataset id>-<column>-<kind>`.
- **A figure with no data of its own.** Its panels' default dataset is the
  first package it plots from, not an empty `<figure id>-data`.
- **A figure added directly** (`project.add_figure(fig)`, not through a
  figure package) is checked the same way: the project must have added the
  dataset packages it plots from, with the same `dataSha256`.
- **Date columns** are handed out as `datetime64` when numpy reads every
  value as a date, and otherwise as their text; plotted, they make the panel
  a time axis and refer to the package's column.
- **Bundling.** `LL bundle` takes a `.lldsf.local` to a `.lldsf` (default)
  or `.llds`; its `dataSha256` is unchanged, so figures built against the
  local package still match the bundled one.
