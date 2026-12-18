# Implementation plan: incremental building (`.pfig`/`.pfigf`, `.llf`/`.llf.local`, `FigureContext`)

> **Superseded** by `~/dev/lightspeed/doc/seriessource.md` §15: datasets are
> seriessource recordings (`.ssrec`). Kept for its history; what it says of
> the `.local` names, local residency and dataset packages no longer holds.

**Status: Phases 1-3 implemented (unreleased, after 0.0.28):
`src/limelight/local_files.py`, `src/limelight/bundle.py`,
`src/limelight/figure_package.py`, `FigureContext` in
`src/limelight/writer.py`; tests in `tests/test_local_files.py`,
`tests/test_figure_context.py` and `tests/test_figure_package.py`.** Where it differs from the text below:

- Signing a local source is allowed: the signature is over the file's
  SHA-256, which every read checks, and `LL bundle` keeps it. What is
  refused is `LL verify` on a `.local` package.
- A `.limelight` *folder* (rather than zip) still opens and writes without a
  warning; only `.ll` folders are deprecated.
- A proof PDF of `report.llf.local` is `report.pdf`, as for `report.llf`.
- `LL pdf` exits 1 (printing `FAILED` and each figure's error) when any
  figure cannot be drawn, so a changed local file fails a Snakemake proof
  rather than passing it with a notice in the figure's place.
- `FigureContext` refuses a `preview_dpi` of zero or less.
- `spec.json` is not plain `dataclasses.asdict()`: each object is tagged
  with its class, since several fields hold one of a few classes (and a
  dropdown and a slider have the same fields), and only the writer's own
  data classes are read back. It also holds the datasets' definitions;
  `manifest.json` lists each data file with its SHA-256 and size, and each
  local file with its path.
- Reading a package checks every file's size and SHA-256, that member paths
  (symlinks included) stay inside it, and that no Dhall fragment in it
  imports anything: indexes and actions are Dhall spliced into the
  project's manifest, and the evaluator follows local imports.
- `write_pfig` takes `views=` (`fig.view(id=...)` builders or
  `FigureView`s, each needing an id) and `overwrite=`. A `.pfig` zip copies
  local data in, as `write_archive` does.
- mpl_capture's automatic share-group names are numbered per process; a
  package renames them `<figure id>-share-<n>` so the same figure writes the
  same bytes in any process.
- The preview is drawn on a copy of the figure, so the script's figure is
  untouched, and gets tight layout unless the script chose a layout.
- A captured figure cannot bind (by `dataset_id`) to a dataset that came
  from a figure package.
- Not done: `LL bundle` of a `.pfigf.local`, and `LL preview-figures`.

## Context

Multi-figure reports are built through Snakemake. Today, a report's
data-driven figures all build in one Snakemake rule, because there is
nowhere to hang a per-figure rule: `CapturingFigure`s are built and added to a
`LimelightProject` in one process, with no file written per figure. Even
where a per-figure file does exist (a large series' HDF5), rebuilding the
whole project re-copies/re-encodes every figure's data from scratch, whether
or not that figure actually changed. As reports grow (the motivating case:
a long thesis, rebuilt repeatedly while drafting), this gets expensive.

This was worked out over an extended design discussion and written up as two
docs (`doc/design/incremental-building.md`,
`doc/design/capturing-figure-best-practices.md`). This plan turns that design
into actual code. **Nothing described in those docs is
implemented yet** - this is the first implementation pass.

The design, in one paragraph: every Limelight package - and, new, every
*figure* package - has two independent properties: container (folder vs.
archive) and residency (bundled bytes vs. a local-path-plus-hash reference,
alongside the existing remote-URL residency). A figure compiles once into a
small `.pfig`/`.pfigf` package (spec + data, optionally local-referenced);
`project.add_figure_package(...)` glues precompiled figures into a project
cheaply; bundling (copying every local reference's real bytes in) happens
once, deliberately, right before something needs to leave the machine - not
on every build.

## Scope for this pass

Everything below is in the library. Migrating existing report builds to it
(their Snakefiles and figure scripts to `.pfigf`, their `_build/*.ll`
outputs to `.llf`/`.llf.local`) is a **follow-up once this lands**, not part
of this plan; a report whose figures are plain `add_image()` PNGs/SVGs
rather than `CapturingFigure`s is barely affected either way. The in-app viewer toolbar/fallback ideas
from the design discussion were explicitly rejected (see "deliberately not
done" in `incremental-building.md`) and are not part of this plan.

Local paths may be absolute or relative to the directory containing the
package; there is no configured data root (decided; see the design doc's
"Decided: where local paths resolve from"). The `LL preview-figures` fast
preview CLI verb is lower priority and deferred to a later pass; land
`.pfig`/`.llf.local`/`bundle` first since the preview tool only consumes
`.pfig` previews that have to exist first anyway.

**This implementation pass covers Phase 1 only** (suffixes and residency).
Phases 2-3 (`FigureContext`, `.pfig`/`.pfigf` figure packages) are described
below for continuity but are follow-up work, not part of this pass.

## Current code this touches

- `src/limelight/reader.py`: `PACKAGE_SUFFIXES = (".limelight", ".ll")`
  (line 32); `open_limelight()`/`LimelightPackage.__init__` dispatch on
  `path.is_dir()` vs. `zipfile.is_zipfile()` (lines 35-60), **not** on
  suffix - suffix is only used for the overwrite-safety allowlist in
  `writer.py` and for file-dialog filters. `LimelightPackage.path` holds the
  original path given (not the extracted-zip root), which is what the
  read-time `.local` gate checks against.
- `src/limelight/writer.py`:
  - `HdfDataset` (line 1353): already has two residencies - bundled
    (`hdf5_source_path`, copied by `write_source_file`) and remote (`url`
    + `sha256` + `size_bytes`, gated by `allow_download`). Adding `local_path`
    is a third, parallel field, same shape as remote's.
  - `write_folder()` (line 3773): the overwrite-safety check
    (`package_root.suffix not in PACKAGE_SUFFIXES`) and the per-dataset
    write loop (`dataset.write_csv(...)`, `hdf_dataset.write_source_file(...)`)
    are where residency enforcement plugs in.
  - `write_archive()` (line 3816): builds a folder via `write_folder` then
    zips it - this already can't produce a `.local` output once `.local`
    is suffix-gated, but it will need to bundle local sources (Phase 1
    item 5).
  - `FigureSpec` (line 1854), `Panel` (line 1556), `LineArtist`/`ScatterArtist`/
    `StemArtist`/`TimeSeriesArtist` (lines 1454-1647) are plain dataclasses -
    serialize cleanly via `dataclasses.asdict()`. **One wrinkle**: `Panel.lines`
    is `Sequence[str | tuple[str, str] | LineArtist]` (a shorthand union,
    normalized today by the existing `_to_lines()` helper, line 1600) - a
    spec serializer must run that normalization first so `spec.json` always
    stores fully-expanded `LineArtist` entries, not raw shorthand. Everything
    else that looks like it might be exotic (`AxesAction` at line 2319,
    `ControlParameterDataType` at line 1656, `RawFigureViewAction` at line
    2311) is already just `{"expression": "<pre-rendered Dhall source>"}` -
    trivially JSON-safe, no new logic needed for those.
  - `PageGeometry` (line 237) and `Typography` (`typography.py`) are what
    `FigureContext` reuses: `LimelightProject.__init__` (line 2923) already
    takes optional `page`/`typography` defaulting to `PageGeometry()`/
    `Typography()`.
- `src/limelight/geometry.py`: `DEFAULT_PAGE_WIDTH_MM = 210.0` etc. (A4) -
  `FigureContext.default()`'s page default.
- `src/limelight/images.py`: `DEFAULT_MAX_WIDTH`/`DEFAULT_JPEG_QUALITY` -
  the existing precedent for "a standard default resolution constant" that
  `FigureContext`'s `preview_dpi` default should mirror.
- `src/limelight/mpl_capture.py`: `CapturingFigure` (line 1656) - gains
  `write_pfig()`. `CapturingFigure.savefig()` (line 1815) already shows the
  established "thin wrapper, real-figure-is-the-source-of-truth" pattern
  to follow.
- `src/limelight/cli.py`: `COMMANDS` tuple (line 38) and the subparser
  block (~line 131 on) - gains a `bundle` subcommand alongside
  `json`/`summary`/`verify`/`pdf`/`meta`.
- `src/limelight/hdf_sources.py` / `remote_files.py` / `largeseries_bridge.py`:
  where an `HdfDataset`'s backing file is actually opened for reading at
  render time (`hdf_file_path`/`remote_file_of`/`download`/
  `RemoteFileNotDownloaded`) - this is where local-path resolution has to
  plug in on the read side, parallel to the existing remote-file handling.

## Implementation phases

### Phase 1 - suffixes and residency (this pass)

1. `PACKAGE_SUFFIXES` becomes two sets: zip-form (`.limelight`, `.ll`) and
   folder-form (`.llf`), plus a separate local-folder check
   (`name.endswith(".llf.local")` - `Path.suffix` only sees the last
   component, so this can't be a simple suffix-in-set check; see the design
   doc's "A note on `Path.suffix`"). `.ll` folders are deprecated, not
   dropped: for this release `write_folder()` still accepts a `.ll` folder
   target and `open_limelight()` still opens one, each emitting a
   `DeprecationWarning` pointing at `.llf`/`.llf.local`; `.ll` becomes
   zip-only in the following release.
2. `open_limelight()`'s dispatch stays `is_dir()`/`is_zipfile()` (unchanged -
   it already doesn't care about suffix), but gains the read-time
   enforcement: resolving an `HdfDataset`'s `local_path` is refused unless
   the opened package's name ends `.llf.local` (or, for the figure-package
   case in phase 3, `.pfigf.local`) - a manifest with a local-path-shaped
   entry, opened through a plain `.llf`, is a corrupt package, not something
   to silently honor. The name is checked as the caller gave it, before
   `path.resolve()`: `LimelightPackage.path` is stored resolved
   (`reader.py:47`), so keep the original name alongside it for this check.
   The suffix only guards against mistakes; resolution itself follows the
   design doc's "Local-path rules", in a new resolver - not
   `LimelightPackage.package_path()`, which refuses paths outside the
   package by design: resolve relative paths against the package's
   directory; refuse UNC/network paths (parsed with `ntpath`, covering
   `//host/...`, `\\?\UNC\` in any case, and URLs) before opening; refuse
   anything `os.stat` says isn't a regular file; check full sha256 +
   `size_bytes` before using any byte, as a hard error. The HDF5 readers
   open by path, so the check-then-open window is accepted, not closed.
3. `HdfDataset` gains `local_path: Path | None` alongside its existing
   `url`/`sha256`/`size_bytes` remote fields, same shape, no network/download
   gate. `write_source_file()` skips the copy for a local source (mirroring
   the existing `if self.url is not None: return` early-out for remote).
   `url` and `local_path` are mutually exclusive: setting both raises
   `ValueError` when the `HdfDataset` is created.
   A relative `local_path` given in Python means relative to the current
   working directory, like any other path; the writer rewrites it relative
   to the directory containing the package (`os.path.relpath`) so the
   manifest always means "relative to the package". Absolute paths are
   stored as given. On Windows, a source on a different drive from the
   package can't be made relative, so it's stored absolute. The writer
   records the full sha256 + `size_bytes` of each local source through the
   same verified-hash cache the reader uses (keyed by resolved path, size,
   mtime; stored in the user's cache directory, never in a package), so an
   unchanged multi-GB source isn't re-hashed on every build.
4. `write_folder()`'s overwrite-safety check extends to the new suffixes;
   before writing, it checks every source's residency against the target's
   suffix - a local source going to a plain `.llf` target is a hard `ValueError`
   with a clear message, not a silent partial write. Only local sources are
   checked: remote sources stay allowed in plain packages, as today.
5. `write_archive()` needs no new suffix check - zip targets never admit
   `.local` suffixes, so every `write_archive()` call requires full
   bundling by construction. It does need new logic to *do* that bundling:
   resolve, verify and copy in any local sources (the same code path as
   `LL bundle`, item 6) as part of the `write_folder()` call it already
   makes internally.
6. `LL bundle <path.llf.local>` CLI verb (`cli.py`): resolves each local
   source, verifies its hash against what the manifest recorded (hard error
   on mismatch - that's the whole point of recording the hash), copies the
   bytes in, writes the non-local twin. Remote sources are left remote, not
   downloaded.
7. `LL verify`/signing (`signing.py`): refuse `.local` outright.

Tests: suffix dispatch (new + existing suffixes, compound `.llf.local`),
writing and opening a `.ll` folder still works but warns,
round-trip bundled vs. local `HdfDataset` through `write_folder`, the
write-time refusal, the read-time refusal (open a hand-crafted `.llf`
manifest with a local-path entry, confirm it errors rather than resolving
it), `LL bundle` end-to-end, `LL verify`/sign refusing `.local`; and the
local-path rules - UNC paths (`\\host\`, `//host/`, `\\?\UNC\` in any
case) and URLs are refused without being opened, a symlink named `x.llf`
pointing at a `.llf.local` folder is refused local resolution, a second
write of an unchanged source hits the hash cache instead of re-reading it,
an `HdfDataset` with both `url` and `local_path` raises, a plain `.llf`
with remote sources still writes and `LL bundle` leaves them remote, a
relative path written from one working directory
resolves correctly when the package is read from another, a FIFO, device
or directory is refused, a
wrong-hash or wrong-size file is refused at read time and at bundle time.

### Phase 2 - `FigureContext` (follow-up)

New dataclass (`writer.py`, next to `PageGeometry`): `page: PageGeometry`,
`typography: Typography`, `preview_dpi: int`, `draft_watermark: bool = True`,
with `FigureContext.default()` (A4, built-in typography) and
`FigureContext.from_project(project)`. The `preview_dpi` default is
`DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI = 150` (decided), named after `images.py`'s
`DEFAULT_MAX_WIDTH` convention.

Tests: defaults match `PageGeometry()`/`Typography()` and `preview_dpi`
is 150; `from_project` pulls
a project's actual page/typography; `draft_watermark` defaults `True` on
both constructors (per the design doc, deliberately not varying between
them).

### Phase 3 - `.pfig` / `.pfigf` figure packages (follow-up)

1. A figure-package writer/reader, reusing phase 1's container dispatch
   (folder vs. zip by `is_dir()`/`is_zipfile()`, not suffix) and residency
   enforcement (same local/bundled rules, same `.pfigf.local` read-time
   gate) rather than duplicating them - likely a thin wrapper module
   (`figure_package.py`) over the same primitives `writer.py`/`reader.py`
   already expose, not a parallel implementation.
2. Contents: `manifest.json` (format version, figure id, `sha256Prefix8`
   of the data payload - same fingerprinting convention `Dataset`/
   `HdfDataset` already use), `spec.json` (the figure's `FigureSpec` +
   any attached `FigureView`s, via `dataclasses.asdict()` after running
   `Panel.lines` through `_to_lines()`), the data (`data.csv`, or the
   existing HDF5 file verbatim - uncompressed in the zip form - or, for
   `.pfigf.local`, nothing but a path+hash), and optionally
   `preview.png`/`preview.svg`.
3. `CapturingFigure.write_pfig(path, *, context: FigureContext | None = None)`
   (`mpl_capture.py`): does what `add_mpl_figure` does today (capture into
   a `FigureSpec` + dataset columns) but writes the standalone package
   instead of registering into a project's lists; renders the preview using
   `context.page`/`context.typography`/`context.preview_dpi` (falling back
   to `FigureContext.default()`), stamps it per `context.draft_watermark`,
   and strips matplotlib's embedded metadata (creation date, version) so
   the same figure always writes the same bytes.
4. `LimelightProject.add_figure_package(path)` (`writer.py`): reads
   `manifest.json`+`spec.json` only (cheap regardless of data size),
   registers the `FigureSpec` directly into `self.figure_specs`, and
   registers the data the same way a directly-added `HdfDataset`/`Dataset`
   is - deferred to `write_folder()` time, carried forward as a local
   reference if that's what it is. A relative local path is rebased on the
   way: resolved against the figure package's directory, then re-expressed
   relative to the project's directory at write time (see "Using one" in
   the design doc). Explicitly does **not** forward the
   preview into the project in any form (see "deliberately not done" in the
   design doc) - no code needed for that, just don't write it.

Tests: round-trip `write_pfig` → `add_figure_package` → `write_folder`/
`write_archive`, for both a small `CapturingDataset`-backed figure and a
large-series one, bundled and `.local`; a figure with attached `FigureView`s
(say, a figure with three zoom windows) round-trips with its views intact; writing the
same figure twice produces byte-identical packages, previews included; a
`.pfigf.local` in `_build/figures/` with a relative local path, added to a
project written to `_build/`, still resolves to the same file; a project
assembled entirely from `.pfigf.local` figures is itself a valid
`.llf.local` (phase 1's write-time check accepts it, `LL bundle` resolves
it).

## Verification

- `pytest tests/` (existing suite must stay green throughout - there are
  already-known, pre-existing unrelated failures in `test_dhall_subset.py`/
  `test_figure_panels.py`/`test_writer_text.py` per earlier sessions; don't
  let phase changes add new ones).
- New tests per phase, as listed above, covering both the happy path and
  the refusals (write-time, read-time, verify/sign).
- An end-to-end check once phase 3 lands: build a report one figure at a
  time - each figure written with `write_pfig`, the report assembled with
  `add_figure_package` - and confirm `write_folder`/`LL pdf` on the result
  match the direct `add_figure` path. `examples/example40_incremental/`
  does this, under Snakemake.
