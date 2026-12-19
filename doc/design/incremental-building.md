# Incremental building

> **Superseded** by `~/dev/lightspeed/doc/seriessource.md` §15: datasets are
> seriessource recordings (`.ssrec`). Kept for its history; what it says of
> the `.local` names, local residency and dataset packages no longer holds.

**Status: design doc. Phases 1-3 - suffixes, local residency, the
local-path rules, `LL bundle`, `FigureContext` and figure packages - are
implemented (unreleased, after 0.0.28); `LL preview-figures` and bundling a
`.pfigf.local` are not.** This
records a design worked out for building large, multi-figure reports (a
thesis chapter, a shared investigation writeup) without paying full rebuild
cost on every change, and without copying large datasets around more than
once.

## The problem

A Limelight project with several data-driven figures is built today as one
step: a script loads its data, builds every `CapturingFigure`, and calls
`project.write(...)`, which re-encodes every figure's data into the
package from scratch - even for figures whose underlying data and code
haven't changed since the last build. Two things make this worse as a report
grows:

- **No per-figure intermediate file.** `CapturingFigure`s are built and
  added to a `LimelightProject` in one process; there is nothing to write
  to disk per figure, so a build tool (SCons, in this repo) can't give a
  figure its own rule and skip it when nothing about it changed. The whole
  report rebuilds as one unit.
- **Rebuilding always re-copies data.** Even where there is a per-figure
  file already (a large series' backing HDF5), the common path for small
  datasets re-walks the in-memory arrays through `csv.writer` on every
  `write()` call. For a report with many figures over large sources,
  repeating that on every build - including builds where most figures
  haven't changed - gets expensive.

The goal: let each figure compile once into its own small, content-addressed
unit; let a report's build glue those units together cheaply; and let the
expensive step - actually bundling a figure's full data into something
self-contained and shareable - happen rarely, on purpose, not on every
build.

## Two independent axes

Every Limelight package - and, with this design, every figure package - has
two independent properties:

- **Container**: a folder, or an archive with the same layout. This already
  exists for projects (`.llf`/`.limelight`).
- **Residency**: whether every piece of data the package needs is actually
  inside it (**bundled**), or whether some of it is a reference - a path and
  a content hash - to a file that has to be resolved from somewhere else
  when the package is actually read (**local**, or the pre-existing
  **remote**, over HTTP).

These are independent, but not every combination is useful or safe, which is
where the naming below comes from.

## Suffixes

| | bundled | local |
|---|---|---|
| project, folder | `.llf` | `.llf.local` |
| project, zip | `.limelight` | *(doesn't exist)* |
| figure, folder | `.pfigf` | `.pfigf.local` |
| figure, zip | `.pfig` | *(doesn't exist)* |

The pattern: a bare suffix is always an archive, always fully bundled; `+f`
is the folder form; `+f.local` is the folder form that may contain
unresolved local references. **There is no zip form of `.local`.** A
`.local` package is explicitly not self-contained, so the usual reason to
zip something - one portable file - doesn't apply; it also means "can this
be a zip" is itself a sufficient check for "must this be fully bundled," no
separate rule needed.

`.limelight` is kept exactly as it is today (an existing, user-facing,
OS-registered file type); `.ll` becomes an accepted synonym for the same zip
form rather than meaning "folder" as it does today. `.llf` takes over the
"folder" meaning `.ll` currently has.

**Not an immediate switch.** For one release, a `.ll` *folder* still works
- writing one and opening one both succeed - but emits a
`DeprecationWarning` saying to use `.llf` (or `.llf.local`). Only the
release after that does `.ll` mean zip only. Opening is unaffected either
way, since the reader tells folders from zips by looking at the path, not
the suffix; what changes is which suffix `write` accepts.

**Migration note:** a build that writes a folder named `<name>.ll` should
move to `.llf` or `.llf.local` during that release - a one-line change to its
output name (and the matching build step's output), not a design
question. This repo's examples already write `.llf`.

## Residency, concretely

Today, `HdfDataset` already has two residencies: bundled (the real bytes
copied into the package by `write_source_file`), and remote (a `url` +
`sha256` + `size_bytes`, fetched over HTTP on demand, gated by an
`allow_download` callback). **Local is a third, parallel residency**: a
`local_path` + `sha256` + `size_bytes`, read straight off the local
filesystem instead of fetched or embedded - no network, no download gate,
since it's the machine that built the package. A source has exactly one
residency: setting both `url` and `local_path` is a `ValueError` when the
dataset is created.

Residency is a property of **one source**, not of a whole package. A project
can have one huge raw instrument log that always stays local and a tiny
synthetic diagram that's always bundled, in the same build. "Build this as
`.llf` vs `.llf.local`" is then just: are there any *local* sources left
when I write? If yes, and the target is a plain `.llf`, refuse; if the
target is `.llf.local`, that's fine (and a `.llf.local` doesn't *have* to
contain any local sources - it's permitted to, not required to).

Remote sources don't count. A URL + sha256 + size is already portable - it
means the same thing on any machine - so remote sources stay allowed in
plain `.llf`/`.pfigf` packages and zips exactly as they are today, and
bundling leaves them remote rather than downloading them. Only local
references tie a package to the machine that made it.

## Enforcement

The suffix only matters if it's actually checked in the right places:

- **Write** (`write`/the equivalent for figures): before writing,
  check every source's residency against the target path's suffix. A local
  source going to a plain `.llf`/`.pfigf` target is a hard error with a
  clear message ("this project references local files; write it as
  `*.llf.local`, or bundle it first"). Writing to a zip target
  (`.limelight`/`.ll`/`.pfig`) always fully bundles first, as part of the
  same `write`-to-a-zip call that already builds a folder and zips it -
  there's no separate "refuse to zip" path needed, because `.local` zip
  paths don't exist to be given.
- **Read** (`open_limelight`/the figure-package equivalent): the reader must
  refuse to resolve a local-path reference unless the file it is opening is
  itself suffixed `.local` - checked on the name as given, *before*
  resolving symlinks, so a link named `x.llf` pointing at a `.llf.local`
  folder is treated as the plain `.llf` it claims to be. A manifest that
  happens to contain a local-path-shaped entry, opened through a plain
  `.llf`/`.pfigf` path, is a corrupt package, not something to silently
  honor. The suffix only guards against honest mistakes, though, not
  hostile packages: anyone can name a folder `x.llf.local`, and its
  manifest then chooses which paths on the reader's machine get opened. The
  protection against that is "Local-path rules" below.
- **Verify / sign**: refuse `.local` outright. Signing a package is a
  promise about its exact bytes; a `.local` package's local-referenced
  bytes aren't even guaranteed to exist on the machine doing the verifying,
  so there's nothing meaningful to attest to beyond "the parts that happen
  to be bundled."
- **Render on your own machine** (opening in the desktop app, `LL pdf` for a
  quick proof while iterating): **allowed** for `.local`. This isn't making
  any portability promise - it's reading your own files, the same as any
  other local build step would. This is also the actual point of `.local`:
  a long document with many large figures gets fast proof PDFs throughout
  drafting, without ever paying a bundling cost until the document is
  actually finished.

The dividing line is "does this operation produce or validate something
meant to leave this machine" (refuse `.local`) vs. "does this just read
files that are already here" (`.local` is fine).

### A note on `Path.suffix`

`pathlib.Path.suffix` only returns the last component, so
`foo.llf.local` needs `path.suffixes[-2:] == [".llf", ".local"]` (or a plain
`path.name.endswith(".llf.local")`) rather than today's single-suffix
check in `write`'s overwrite-safety logic and in `PACKAGE_SUFFIXES`.

### Local-path rules

A `.local` package may come from someone else, so every local reference is
treated as untrusted input. Local references point outside the package on
purpose, so they get their own resolver - never `LimelightPackage.package_path()`,
which (correctly) refuses anything that escapes the package root.

- **No network paths.** Refuse UNC paths and URLs before anything is
  opened - on Windows, merely opening a UNC path sends the user's NTLM
  credentials to that host, so this check can't wait for the hash. Parse
  with Windows path rules (`ntpath`/`PureWindowsPath`), not string prefixes:
  `\\host\share\...`, `//host/share/...`, the `\\?\UNC\...` long form
  in any letter case, and `file:` or any other URL are all network paths.
  (A drive letter mapped to a share, e.g. `Z:`, can't be told apart and is
  accepted: the user set that connection up, and the hash still applies.)
- **Only regular files.** Refuse directories, FIFOs, sockets and devices
  (`/dev/zero`, Windows `CON`/`NUL`/`\\.\` device paths), checked with
  `os.stat` on the resolved path.
- **sha256 always enforced.** The manifest records the full sha256 (not
  `sha256Prefix8`) and `size_bytes` of every local source. The reader
  checks both before using any byte, at read time and at bundle time alike,
  and a mismatch is a hard error, never a warning. This is what stops a
  hostile manifest from reading out a private file: it can't name the hash
  of a file whose contents it doesn't already know.

  The HDF5 readers (`h5py.File`, lightspeed's cache) open by path, not by
  handle, so there is a small window between the check and the real open
  in which the file could be swapped. That is accepted: exploiting it needs
  write access to the user's own files, at which point the user has bigger
  problems.
- **Hashes are cached, on the user's machine only.** Hashing a large source
  in full on every write and every open is the cost `.local` exists to
  avoid, so both the writer (recording the hash) and the reader (checking
  it) share one cache of verified hashes keyed by (resolved path, size,
  mtime). The cache lives in the user's own cache directory, never inside a
  package - a received package is attacker-controlled. A hit still
  *compares* the cached hash against the manifest's; the cache only saves
  re-reading the file.

  Known, accepted gap: a file changed without changing its size or mtime
  (some copy tools preserve the original mtime) is trusted with its old
  cached hash. This is the same trade-off make and Snakemake make, and it
  isn't a security hole - causing it needs write access to the user's own
  files.

## Bundling

Bundling converts a `.local` package into its non-local twin:
`foo.llf.local` → `foo.llf`, `figure-b.pfigf.local` → `figure-b.pfigf`, or
either into the zipped form directly. Remote sources are left remote. For
each local source, it resolves the current file at `local_path`, checks its
hash against what the manifest recorded (refusing on a mismatch - the whole
point of recording the hash is to catch "the source changed under me"; see
"Local-path rules"), and copies the bytes in.

This should be both an explicit CLI verb (`LL bundle foo.llf.local`,
alongside `LL verify`/`LL pdf`) and something `write`
can do implicitly when asked to produce a non-local target from a project
that currently holds local sources.

## The figure package: `.pfig` / `.pfigf`

A figure package is the unit that lets one figure become one build step.
It contains everything `project.add_figure(...)` needs, already compiled,
without needing the original `CapturingFigure`/matplotlib objects alive:

- `manifest.json` - a format version, the figure's id, and the content hash
  of its data payload (the same `sha256Prefix8` fingerprinting convention
  `Dataset`/`HdfDataset` already use).
- `spec.json` - the figure's `FigureSpec` (panels, artists, any attached
  `FigureView`s - e.g. a figure's three zoom windows travel with it, since
  they reference its dataset and don't make sense split apart) as plain
  JSON. These are already plain dataclasses (`dataclasses.asdict()`), so
  this needs no new serialization logic - the final Dhall rendering still
  only happens once, when the project itself is written.
- the data: either an already-CSV-encoded `data.csv` (small, in-memory
  `CapturingDataset`-backed figures), or the existing HDF5 file verbatim,
  for large series - stored uncompressed in the zip form, since HDF5 is
  already dense binary and re-compressing it wastes time for no benefit.
  For a `.pfigf.local`, there is no data file at all - just a path + hash in
  the manifest.
- optionally `preview.png`/`preview.svg` - the rendered preview, so a
  `.pfig` can be eyeballed without opening Limelight at all. Since this is
  explicitly a build intermediate, it can carry a diagonal "DRAFT" watermark
  (on by default; see `FigureContext` below) to make that obvious at a
  glance. Its embedded file metadata (matplotlib's creation date and
  version) is stripped, so the same figure always produces the same bytes.

This **replaces** an ad hoc `preview-*.png` convention in a report's
figure scripts, not just overlaps with it: once `fig.write_pfig(...)`
exists, there is no reason for a `build_figure_*.py` script to call
`fig.savefig(...)` itself at all. `write_pfig` renders and embeds the
preview as part of writing the package, so a shared helper naming preview
files, and the `savefig` call in every figure script, go away entirely -
there's exactly one place a preview gets rendered, not one per figure script
plus a shared path-naming helper to keep them consistent.

### `FigureContext`: what a figure needs before there's a project

A figure carries three largely-independent size/style knobs today, which
is worth untangling before `write_pfig` has to pick values for its preview:

1. `mpl_subplots(figsize=(w, h))` - the real matplotlib `Figure`'s size in
   inches. This drives the preview's proportions (and, via
   `_follow_the_real_figure`/`place_panels`, the interactive figure's own
   panel layout too - it already isn't *just* a preview-only setting).
2. `dpi=` passed to today's `fig.savefig(...)` - a resolution choice for the
   raster file, with no effect on anything else, currently picked ad hoc per
   figure (`dpi=110` for one, `dpi=150` or `dpi=200` for another) with no
   particular reasoning behind the differences. `FigureContext` replaces these with one standard default,
   150 dpi.
3. `FigureSize(width=..., aspect=...)` passed to `.configure(...)` - the
   *story's* displayed size for the interactive figure. This is a different
   rendering entirely (the app/PDF's own layout), not a description of the
   preview raster, and can legitimately disagree with the matplotlib
   figure's own proportions (a `FigureSize(aspect=0.45)` against a `(9, 4)`
   - aspect ≈0.44 - matplotlib figure, close but not required to match). `FigureSize` stays exactly what it is today either way - it has
   no bearing on the preview raster, only on how the "interactive" figure
   lays out in the story once the package is opened.

Rather than inventing a one-off `preview_dpi`/`draft_watermark` parameter
pair for `write_pfig`, these belong to a reusable bundle, because a project
already has almost exactly this shape: `LimelightProject` takes an optional
`page: PageGeometry` (default: A4 - `210x297mm`, 15mm margins, see
`geometry.py`'s `DEFAULT_PAGE_WIDTH_MM`) and an optional `typography:
Typography` (default: the built-in type scale), each applying when the
project says nothing. `FigureContext` is that same idea, usable *before*
there's necessarily a project to ask:

```python
@dataclass(frozen=True)
class FigureContext:
    """What a figure needs to render itself before there's necessarily a
    project to ask: page geometry (so a preview is sized to the column it
    will actually sit in), typography (so a preview looks like the
    finished figure, not a generic matplotlib default), and whether its
    preview should carry a "DRAFT" stamp."""

    page: PageGeometry = PageGeometry()        # defaults to A4
    typography: Typography = Typography()      # defaults to the built-in type scale
    preview_dpi: int = DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI  # 150
    draft_watermark: bool = True

    @classmethod
    def default(cls) -> "FigureContext":
        """Used when nothing says otherwise - tuned for generating a
        render as if for an A4 PDF, since that's the common case."""
        return cls()

    @classmethod
    def from_project(cls, project: "LimelightProject") -> "FigureContext":
        """The context a specific, already-in-hand project actually wants -
        same page/typography fidelity, same watermark default."""
        return cls(page=project.page, typography=project.typography)
```

`draft_watermark` defaults to `True` on *both* constructors, deliberately -
it isn't about how much is known about the eventual project, it's about
what the preview itself is for. A `.pfig`'s bundled preview is never the
deliverable (the real rendering always comes from the app/PDF pipeline
drawing live from `spec.json` + data, see "Fast preview, not a render"
below), whether or not the figure happened to be built with a specific
project in hand - so the watermark should stay on by default either way,
with an explicit override (`dataclasses.replace(context,
draft_watermark=False)`) for the rare case a clean, unwatermarked preview is
wanted for some other purpose.

One honest limitation: `from_project(project)` only helps when a figure
script has a live project object in hand, which the fully decoupled "each
figure is its own build step" setup usually won't - that's the point of
the split. In practice, independent figure scripts render previews against
`FigureContext.default()`; if a report's actual project ends up using a
non-default page/typography, the preview is a close approximation, not a
pixel-perfect one. A report that wants exact preview fidelity can work
around this cheaply without any new mechanism, since `FigureContext` is
just plain data - declare one shared instance once (in a module every figure script
imports, like `examples/example40_incremental/common.py`) and have every
figure script import and pass it.

### Building one

A `CapturingFigure` gains `fig.write_pfig(path, *, context:
FigureContext | None = None)` (falling back to `FigureContext.default()`),
doing what `project.add_figure(fig)` does (capture → `FigureSpec` + dataset
columns) but writing the result to a standalone package instead of
registering it into a project's in-memory lists.

A figure written with the builders - a table, a figure that has no
matplotlib equivalent - is a `Figure`, made without a project as a captured
figure is, and naming the datasets it draws from: `Figure(id=...,
title=..., table_views=[...], datasets=[dataset_package_path])`, or
`Figure.line(...)` for one panel. `fig.write_pfig(path, *, views=(),
context=None)` writes it; a report adds it with `project.add_figure(fig)`
instead. The package holds the figure, the views given and the data of its
own sources; a dataset package it draws from is referred to. Its preview
is drawn as `LL pdf` draws the figure (a table as a matplotlib table), so it
needs the `gui` extra. Examples 01 and 11 package their tables this way,
and example 31 its categorical colorBy and calendar-month figures. Either
way, the package carries the control parameters its figure uses (in a
`visible_when=` match, or set by its form's dropdowns and sliders), and the
report adds them with the figure. A
map whose GeoJSON layer names a file in the package cannot be packaged yet:
no manifest lists that file, so there is nothing to carry it in.

### Using one

`project.add_figure_package(path)` reads `manifest.json` + `spec.json`
(small, cheap, regardless of how big the figure's data is) and registers
the `FigureSpec` directly - no matplotlib, no `CapturingAxes`, no
re-running the figure's own build script at all. The data is handled the
same way a directly-added `HdfDataset`/`Dataset` is: deferred to
`write()` time as a raw byte copy (or, for a `.local` source, just
carried forward as another local reference) rather than re-encoded through
Python.

The package's views come with it, and the story places them by id,
`@figure(view-id)`. A package written without views (`fig.write_pfig(path)`) holds one plain view with the
figure's own id, so the story says `@figure(figure-id)`; so does a figure
the report builds itself and gives no views. A view the report adds - over
a builder figure written in the report, say - is
`project.add_figure_view(view)`, and a figure given one has only the views
it is given. Writing, `LL verify` and opening refuse a story that places a
view the report does not have, by one check (`semantic.check_package`).

Carrying a local reference forward has to rebase it: a relative path
resolves against the directory containing the package it is written in
(see "Decided: where local paths resolve from"), and the figure package
(`_build/figures/figure-b.pfigf.local`) and the project
(`_build/report.llf.local`) usually live in different directories. So
`add_figure_package` resolves each relative path against the figure
package's directory, and the project writer re-expresses it relative to the
project's directory (absolute paths pass through unchanged). Without this,
every relative reference would point at the wrong file - caught by the hash
check, but as a confusing error.

A project assembled entirely from `.pfigf.local` figures is itself,
naturally, a `.llf.local` - `add_figure_package` doesn't need to know or
care that a source arrived via a figure package rather than a direct
`hdf_dataset(local_path=...)` call; it just becomes one more entry in
the project's own source list.

**Deliberately not done:** `add_figure_package` does not carry a `.pfig`'s
preview forward into the project in any form - not copied, not referenced.
It's tempting (it would feed an in-app "draft preview" toggle on an opened
project), but once a project is actually open in the viewer, the viewer's
own render caching already makes repeat views of the real figure cheap -
there's nothing to gain from a second, lesser representation the project
would then have to carry and keep in sync. Previews stay a pre-assembly
thing only (see "Fast preview, not a render" below); once figures are
assembled into a project, you just get the real thing.

### Fast preview, not a render

Each `.pfig`'s own preview is already-rendered and already sitting on disk,
which makes a cheap "does this report look roughly right" view possible
without rendering anything at all - useful in exactly the
long-document case this design started from: checking figures while
drafting prose, over and over, without paying a real render's cost each
time.

This is **strictly a pre-assembly operation**, not something that touches a
project at all - see "deliberately not done" above: once figures are
assembled into a project, there's no link from the project back to the
`.pfig`s it came from, by design, so there is nothing for this to operate
on past that point, and no reason to want it to (the viewer's own caching
already makes an assembled project cheap to look at repeatedly).

So it takes the same input the report's assembling script is about to consume - the
list of `.pfig`/`.pfigf`/`.pfigf.local` paths for one report - and never an
assembled `.llf`/`.llf.local` at all:

```
LL preview-figures _build/figures/trace.pfigf.local _build/figures/scatter.pfigf ...
```

- it assembles each figure's `preview.png`/`.svg` in whatever order they're
  given, **by reference, never by copying** - consistent with `.local`
  residency generally: the point is to avoid moving bytes around, not just
  to avoid re-rendering them;
- it always carries the `draft_watermark` the previews were built with,
  with no way to turn it off for the assembled output, so it can never be
  confused with a real build.

This must never feed into `LL pdf` or the app's own rendering, for the
reason covered under "Enforcement" above: a `.pfig`'s preview is a
matplotlib raster that `MplCaptureWarning` already documents as potentially
disagreeing with what `CapturingAxes` actually captured, and the real PDF
renderer draws live from `spec.json` + data specifically so it can apply
print-time controls (`rasterize_above_points`, `raster_dpi`) a fixed-DPI
preview has no notion of. "Fast preview" and "render" stay two completely
separate code paths, with two different reliability guarantees, on
purpose - one never calls into the other.

## A build step per figure

Without figure packages, a report's data-driven figures build in one step,
because there's nowhere to hang a step per figure: every figure is captured
and added to the project in the one process that writes it. Once figures
compile to figure packages, each gets its own step. The examples are built
with SCons: the `SConstruct` at the repository's root gives each example's
`SConscript` two helpers, `env.Step(script, targets, sources)` and
`env.Report(name, sources)`, the report step writing the example's bundle,
`_build/examples/<name>.limelight`, and a proof PDF beside it.
`examples/example40_incremental/SConscript` is the shape:

```python
# The raw readings parsed once, for every figure - see
# capturing-figure-best-practices.md, "Load expensive data once" - into an
# HDF5 file its dataset package refers to in place. A .lldsf.local is a
# folder, so it is named by its manifest, which records the file's SHA-256.
SERIES = "_build/data/series.h5"
READINGS = "_build/data/readings.lldsf.local/manifest.json"

data = env.Step("build_data.py", [SERIES, READINGS], ["common.py", "raw/readings.csv"])
trace = env.Step("build_figure_trace.py", "_build/figures/trace.pfig", ["common.py", READINGS])
scatter = env.Step("build_figure_scatter.py", "_build/figures/scatter.pfig", ["common.py", SERIES])
env.Report("example40-incremental", ["common.py", "story.md", READINGS, trace, scatter])
```

SCons compares contents, so the report and its PDF rerun only when a figure
package's *bytes* changed, or the story did: a figure script edited without
changing what it draws reruns that step alone. Every step also depends on
the library's own source, so a change to Limelight rebuilds the examples.
Packages are written as zips (`.pfig`, `.llds`) wherever they can be, since
a build tool tracks files, not folders; only a `.local` package, which names
a file on this computer, has to be a folder.

Each step starts with `limelight.build.run_here(__file__)`, so it works from
its own folder wherever it was started from, and the paths it names - and the
local paths its packages record - are relative to that folder. The report
step writes to `limelight.build.output_path(default)`: the path the build
gives it as its one argument, else the default.

## Decided: where local paths resolve from

A local reference may be absolute (a file outside the repository, e.g.
`C:\data\readings.csv`) or relative. A relative path resolves
against the directory containing the package - `_build/report.llf.local`
can reference `../data/series.h5` - so a package and its data can move
together, e.g. a repository checked out somewhere else, without anything
needing to be rewritten. `..` is allowed: there is no confinement to a
directory.

There is no configured "local data root": it would be one more thing for a
user to set up and get confused by. Nor is one needed for safety - the
local-path rules (regular files only, no network paths, sha256 always
enforced) are what stop a hostile manifest from reading out a file, since
it can't name the hash of a file whose contents it doesn't already know,
and they apply the same whichever way the path is written. A `.local`
package that needs to go to someone else gets bundled first.

## Build-system principles this design follows

These aren't new - just worth stating as the reasoning behind the design
above, since they're what any incremental build has to get right regardless
of which tool runs it (this repo's examples use SCons, after starting with
Snakemake; see dataset-packages.md, "Writing one", for the difference that
decided it):

1. **One rule, one declared output.** No side-effect files a rule writes but
   doesn't declare.
2. **Pure, deterministic builders.** Same inputs, identical output bytes -
   see `capturing-figure-best-practices.md` for what this means concretely
   for `build_figure_*.py`-style scripts.
3. **Separate "cheap to recompute" from "expensive, should be cached."** The
   spec is cheap; the data is what `.pfig`'s local/bundled split exists for.
4. **Dev-fast and ship-slow are different targets in the same graph**, not
   different code paths - `.llf.local` vs `.llf` turns "do I need to
   re-bundle" into an ordinary staleness question.
5. **No monolithic "build everything" rule**, if real incrementality
   matters - the concrete problem `.pfig` fixes for a report whose figures all build in
   one rule.
6. **Idempotent, pipeline-owned outputs.** Nothing under a build directory
   should ever be hand-edited.
