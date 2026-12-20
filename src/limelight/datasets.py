"""Datasets: each a seriessource `RecordingSpec`, an `.ssrec` beside its files.

A package names its datasets by the paths of their `.ssrec` files
(`"datasets": ["datasets/rig.ssrec"]` in `project.json`); each recording's
`id` is the name figures refer to it by (`rig['force']`). seriessource
reads, checks, writes, bundles and downloads them.

The dataset itself (`Dataset`), reading and writing one
(`read_dataset`, `write_dataset`) and reading its tables (`read_table`)
are `pfig.mpl.data`'s, which capture and drawing share; this module adds
what a report makes: datasets signed by limelight's signers (`csv_dataset`),
HDF5 files described where they are (`hdf_dataset`), and a package's own
reading and saving, whose refusals are LimelightErrors.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

import seriessource as ss
from pfig.mpl import data as _data
from pfig.mpl.data import (  # noqa: F401 - limelight's datasets are pfig.mpl's
    MAX_ARTIST_ROWS,
    ColumnValues,
    CsvColumn,
    Dataset,
    TableData,
    as_dataset,
    blank_invalid,
    column,
    column_cells,
    column_coordinates,
    column_of,
    provenance_of,
    python_values,
    read_dataset,
    read_table,
    write_dataset,
)

from .errors import LimelightError

DATA_TYPES = tuple(ss.DATA_TYPES)


def signer_callables(signers: Sequence[tuple[str, bytes]]) -> list[Any]:
    """`RecordingWriter(sign=...)` callables for (signer, private key) pairs."""
    from .signing import sign_digest, signature_to_json

    def sign_with(signer: str, key: bytes) -> Any:
        return lambda digest: signature_to_json(sign_digest(digest, signer=signer, private_key_bytes=key))

    return [sign_with(signer, key) for signer, key in signers]



def csv_dataset(
    *,
    id: str,
    columns: Mapping[str, CsvColumn | Sequence[Any]],
    title: str | None = None,
    x: str | ss.Column | None = None,
    step: Any = None,
    start: Any = None,
    provenance: Any = None,
    signers: Sequence[tuple[str, bytes]] = (),
) -> Dataset:
    """`pfig.mpl.data.csv_dataset`, signed by each of `signers` ((signer,
    private key) pairs): columns held in memory, written now as a CSV and
    checked. `project.add_dataset(...)` adds it, a `Figure` that draws from
    it names it in `datasets=`, and `write_dataset(...)` saves it for other
    build steps."""
    return _data.csv_dataset(id=id, columns=columns, title=title, x=x, step=step, start=start,
                             provenance=provenance, sign=signer_callables(signers))


@dataclass(frozen=True)
class HdfColumn:
    """One column of `hdf_dataset`: the HDF5 `dataset` (or `column` of a 2-D
    one), and its status codes' dataset (or `status_column` of a 2-D one)."""

    name: str
    dataset: str
    dtype: str | None = None
    label: str | None = None
    unit: str | None = None
    description: str | None = None
    nullable: bool | None = None
    column: int | None = None
    status: str | None = None
    status_column: int | None = None
    categories: Mapping[int, str] | None = None


def hdf_column(
    name: str,
    dataset: str,
    *,
    column: int | None = None,
    dtype: str | None = None,
    label: str | None = None,
    unit: str | None = None,
    description: str | None = None,
    nullable: bool | None = None,
    status: str | None = None,
    status_column: int | None = None,
    categories: Mapping[int, str] | None = None,
) -> HdfColumn:
    """One column of `hdf_dataset`: `dataset` as it stands, or `column` of it
    when it is 2-D (rows × columns). Left out, `dtype` is the dataset's own
    type (`double` for floats, `integer`, `natural`, `boolean`). `status`
    names an integer dataset (or `status_column` of a 2-D one) with a code per
    row, which `hdf_dataset`'s `status_codes` say the meaning of."""
    return HdfColumn(name=name, dataset=dataset, dtype=dtype, label=label, unit=unit, description=description,
                        nullable=nullable, column=column, status=status, status_column=status_column,
                        categories=categories)


def hdf_dataset(
    *,
    id: str,
    hdf5_path: str | os.PathLike[str] | None = None,
    columns: Sequence[HdfColumn | tuple[str, str]],
    x: str | None = None,
    step: Any = None,
    start: Any = None,
    title: str | None = None,
    provenance: Any = None,
    signers: Sequence[tuple[str, bytes]] = (),
    status_codes: Sequence[ss.StatusCode] | None = None,
    url: str | None = None,
    sha256: str | None = None,
    size_bytes: int | None = None,
) -> "Dataset":
    """A dataset of columns in an HDF5 file, described where the file is, and
    checked (block checks on every array): `project.add_dataset(...)` adds it.
    A package written as a folder names the file where it is; one written as
    a zip (or `LL bundle`d) holds a copy.

    The spec is `ss.from_hdf5`'s: a column's type is its dataset's unless
    `hdf_column` says it, and `x` names one of `columns`, or `step` (with
    `start`) makes evenly spaced rows, as there. To it this adds each
    column's label, description and nullability, a column of a 2-D dataset,
    a title, provenance and signatures.

    With `url` the file is downloaded by readers from there: `hdf5_path` is a
    copy of it to check now, or, left out, the file is downloaded once
    (`ss.fetch`, asking nothing) to be checked; `sha256` and `size_bytes` are
    then the file's, as `ss.Url` needs them.

    `status_codes` (`ss.StatusCode`) say what the codes in the arrays'
    `status` datasets mean; left out, seriessource's valid/invalid."""
    arrays = [entry if isinstance(entry, HdfColumn) else hdf_column(*entry) for entry in columns]
    if not arrays:
        raise ValueError(f"hdf dataset {id!r} has no columns")
    remote: ss.Url | None = None
    if url is not None:
        if hdf5_path is not None and (sha256 is None or size_bytes is None):
            remote = ss.Url.of_file(url, hdf5_path)
        elif sha256 is None or size_bytes is None:
            raise ValueError(f"hdf dataset {id!r}: a url with no local copy needs its sha256 and size_bytes")
        else:
            remote = ss.Url(url, sha256, size_bytes)
        if hdf5_path is None:
            (downloaded,) = ss.downloads.fetch([remote])
            hdf5_path = downloaded
    if hdf5_path is None:
        raise ValueError(f"hdf dataset {id!r}: give hdf5_path, or a url")
    path = Path(os.path.abspath(hdf5_path))
    given = {spec.name: spec for spec in arrays}
    try:
        status = {spec.name: spec.status if spec.status_column is None else (spec.status, spec.status_column)
                  for spec in arrays if spec.status is not None}
        made = ss.from_hdf5(
            path, {spec.name: spec.dataset if spec.column is None else (spec.dataset, spec.column) for spec in arrays},
            table=id, x=x, step=step, start=start, id=id, status=status or None, codes=status_codes)
        (table,) = made.tables

        def described(column: ss.Column) -> ss.Column:
            spec = given.get(column.name)
            if spec is None:
                return column
            return replace(column, dtype=spec.dtype or column.dtype, unit=spec.unit, categories=spec.categories,
                           label=spec.label, description=spec.description, nullable=spec.nullable)

        spec = replace(made, title=title, provenance=provenance_of(provenance),
                       tables=[replace(table, columns=[described(column) for column in table.columns])]).checked()
        if remote is not None:
            spec = spec.relocated({path: remote})
        if signers:
            spec = replace(spec, signatures=[sign(spec.signing_digest()) for sign in signer_callables(signers)])
    except ss.Error as error:
        raise LimelightError(f"hdf dataset {id!r}: {error}") from error
    return Dataset(spec)


# --- a package's datasets -----------------------------------------------------


def save_dataset(spec: ss.RecordingSpec, folder: str | os.PathLike[str], stem: str, *,
                 bundle: bool) -> ss.RecordingSpec:
    """`pfig.mpl.data.save_dataset`, a refusal a LimelightError."""
    try:
        return _data.save_dataset(spec, folder, stem, bundle=bundle)
    except ValueError as error:
        raise LimelightError(str(error)) from error


def load_spec(path: Path, *, confine: bool | str, what: str) -> ss.RecordingSpec:
    """A package's `.ssrec` (`pfig.mpl.data.load_spec`), a refusal a LimelightError."""
    try:
        return _data.load_spec(path, confine=confine, what=what)
    except ValueError as error:
        raise LimelightError(str(error)) from error


__all__ = [
    "CsvColumn", "Dataset", "HdfColumn", "MAX_ARTIST_ROWS", "TableData", "as_dataset",
    "column", "column_cells", "column_of", "csv_dataset", "hdf_column", "hdf_dataset", "load_spec", "python_values",
    "read_dataset", "read_table", "save_dataset", "write_dataset",
]


@dataclass(frozen=True)
class SourceProvenance:
    """Where a dataset came from, as its recording's `provenance` says."""

    origin: str | None = None
    release_date: str | None = None
    url: str | None = None
