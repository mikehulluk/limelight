# Design: sharing one dataset between separately-built figure packages

Status: **TODO, 2026-12-02; not started.** Deliberately left out of the
incremental-building work (`incremental-building.md`,
`implementation-plan-incremental-building.md`) to keep that scope
manageable. Shouldn't be hard to implement.

## The problem

Today two figures share a dataset (say two figures both plotting the same
two columns) by object identity: the caller passes the same
`CapturingDataset` arrays into both, and whichever figure is added to the
project first decides the shared `dataset_id`. That only works inside one
project-building process.

With one Snakemake rule per figure, each figure is compiled to its own
`.pfig`/`.pfigf` in its own process, so the handshake can't happen. Without
anything else, each package carries its own copy of the shared data - the
output is correct, the data is just duplicated.

## The idea

`LimelightProject.add_figure_package(...)` dedupes sources by content: when
a package's data source has the same identity as one already registered,
reuse the existing dataset (and its `dataset_id`) instead of adding another.

## What to settle

- **What counts as "the same".** Matching by hash is reliable when both
  figures reference the same file - a shared HDF5, or the same local path +
  sha256. It is *not* reliable for small `CapturingDataset`/CSV data: if B
  and C plot different column subsets, their `data.csv` files differ and
  nothing dedupes. Options: require shared data to come from one upstream
  file (e.g. a `build_data` rule writing an HDF5 both figures reference), or
  dedupe at column level rather than whole-file level.
- **Hash strength.** Use the full sha256 for the identity, not
  `sha256Prefix8`.
- **`dataset_id` and `FigureView`s.** Views reference a dataset by id; when
  the second figure's dataset is folded into the first, its spec and views
  must be rewritten to the surviving id.
- **Order independence.** The result shouldn't depend on which package is
  added first, so that Snakemake's ordering never changes the output bytes.
