"""Datasets: each a seriessource `RecordingSpec`, an `.ssrec` beside its files.

A package names its datasets by the paths of their `.ssrec` files
(`datasets = ["datasets/rig.ssrec"]` in `project.dhall`); each recording's
`id` is the name figures refer to it by (`rig['force']`). seriessource
reads, checks, writes, bundles and downloads them: this module is
limelight's thin layer over it.

- **Making one** (`csv_dataset`, `hdf_dataset`, `array`, `hdf_array`): a
  CSV is written first, with `ss.RecordingWriter`, into a scratch folder
  for this process; an HDF5 file is described where it is. Either way the
  result is a checked spec wrapped in a `Dataset`. A table's `x` is one of
  its columns, or an `ss.Range` (doc/seriessource.md, 7.2), or none.
- **Sharing one** between build steps: `write_dataset(dataset, path)` saves
  `path` (an `.ssrec`) with the dataset's scratch files beside it, and
  `read_dataset(path)` loads it. A figure that plots a dataset read this way
  refers to it, by id and `dataSha256`, rather than holding a copy.
- **Reading one**: `read_table` gives columns as seriessource's types, the
  table's x in lightspeed's axis coordinates (`lightspeed.axis_x`), and
  where a line breaks (`joins_previous`).
- **Packaging one**: `save_dataset` saves a spec in a package, its files
  copied in by `ss.bundle`, which verifies every copy.
"""

from __future__ import annotations

import atexit
import datetime as _datetime
import itertools
import math
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pfig
import seriessource as ss

from .reader import LimelightError

# line, scatter and stem artists read their columns whole: above this many
# rows a column is drawn as a timeSeries artist (lightspeed), or refused. The
# format's rule (pfig).
MAX_ARTIST_ROWS = pfig.MAX_ARTIST_ROWS

DATA_TYPES = tuple(ss.DATA_TYPES)

# Where the writer API's files are written before a package holds them.
_scratch_folder: Path | None = None
_scratch_counter = itertools.count()


def scratch_folder() -> Path:
    """This process's folder for the files the writer API writes: made when
    first needed, removed when the process ends."""
    global _scratch_folder
    if _scratch_folder is None:
        _scratch_folder = Path(tempfile.mkdtemp(prefix="limelight-data-"))
        atexit.register(shutil.rmtree, _scratch_folder, True)
    return _scratch_folder


def scratch_path(stem: str, suffix: str) -> Path:
    """A new file name in its own folder of the scratch folder, `<stem><suffix>`."""
    folder = scratch_folder() / f"{next(_scratch_counter):06d}"
    folder.mkdir()
    return folder / f"{stem}{suffix}"


def _in_scratch(path: str | os.PathLike[str]) -> bool:
    return _scratch_folder is not None and Path(path).is_relative_to(_scratch_folder)


# --- the writer API -----------------------------------------------------------


@dataclass
class ArraySpec:
    """A column's values and what describes it, for `csv_dataset`."""

    values: list[Any]
    dtype: str | None = None
    label: str | None = None
    unit: str | None = None
    description: str | None = None
    nullable: bool | None = None
    categories: Mapping[int, str] | None = None

    def column(self, name: str) -> ss.Column:
        dtype = self.dtype or _infer_kind(self.values)
        nullable = any(_is_missing(value) for value in self.values) if self.nullable is None else self.nullable
        return ss.Column(name, dtype, label=self.label, unit=self.unit, description=self.description,
                         nullable=nullable or None, categories=self.categories)


def array(
    values: Sequence[Any],
    *,
    dtype: str | None = None,
    label: str | None = None,
    unit: str | None = None,
    description: str | None = None,
    nullable: bool | None = None,
    categories: Mapping[int, str] | None = None,
) -> ArraySpec:
    """A column for `csv_dataset`. `dtype` is one of seriessource's column
    types (`double`, `integer`, `natural`, `boolean`, `text`, `category`,
    `date`, `datetime`, `calendarPeriod`); left out, it is taken from the
    values (booleans, whole numbers, numbers, else text)."""
    return ArraySpec(values=list(values), dtype=dtype, label=label, unit=unit, description=description,
                     nullable=nullable, categories=categories)


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value)) or (
        isinstance(value, np.datetime64) and np.isnat(value))


def _infer_kind(values: Sequence[Any]) -> str:
    present = [value for value in values if not _is_missing(value)]
    if not present:
        return "text"
    if all(isinstance(value, (bool, np.bool_)) for value in present):
        return "boolean"
    if all(isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_)) for value in present):
        return "natural" if all(value >= 0 for value in present) else "integer"
    if all(isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, (bool, np.bool_))
           for value in present):
        return "double"
    if all(isinstance(value, _datetime.date) and not isinstance(value, _datetime.datetime) for value in present):
        return "date"
    if all(isinstance(value, _datetime.datetime) for value in present):
        return "datetime"
    if all(isinstance(value, np.datetime64) for value in present):
        units = {np.datetime_data(value.dtype)[0] for value in present}
        # Whole months (datetime64[M]) are calendar periods, "2024-01".
        return "date" if units == {"D"} else "calendarPeriod" if units == {"M"} else "datetime"
    return "text"


def _write_values(column: ss.Column, values: Sequence[Any]) -> Any:
    """`values` as the writer takes them for `column`: no value is None, or NaN."""
    if column.dtype == "double":
        return np.array([math.nan if value is None else value for value in values], dtype=np.float64)
    if column.dtype == "boolean" and not column.is_nullable:
        return np.array(values, dtype=bool)
    if column.dtype == "calendarPeriod" and any(isinstance(value, np.datetime64) for value in values):
        return [None if _is_missing(value) else str(value.astype("datetime64[M]")) for value in values]
    if column.dtype in ("date", "datetime") and any(isinstance(value, np.datetime64) for value in values):
        return np.array(values, dtype="datetime64[D]" if column.dtype == "date" else "datetime64[ns]")
    return list(values)


def signer_callables(signers: Sequence[tuple[str, bytes]]) -> list[Any]:
    """`RecordingWriter(sign=...)` callables for (signer, private key) pairs."""
    from .signing import sign_digest

    def sign_with(signer: str, key: bytes) -> Any:
        return lambda digest: signature_payload(sign_digest(digest, signer=signer, private_key_bytes=key))

    return [sign_with(signer, key) for signer, key in signers]


def signature_payload(signature: Any) -> dict[str, Any]:
    payload = {
        "signer": signature.signer,
        "algorithm": signature.algorithm,
        "publicKey": signature.public_key_b64,
        "signature": signature.signature_b64,
        "signedDigest": signature.signed_digest,
    }
    if signature.signed_at is not None:
        payload["signedAt"] = signature.signed_at
    return payload


def provenance_of(provenance: Any) -> dict[str, Any] | None:
    """A writer's `SourceProvenance` as a spec's `provenance` object."""
    if provenance is None or isinstance(provenance, Mapping):
        return None if provenance is None else dict(provenance)
    found = {"origin": provenance.origin, "releaseDate": provenance.release_date, "url": provenance.url}
    return {key: value for key, value in found.items() if value is not None}


def csv_dataset(
    *,
    id: str,
    arrays: Mapping[str, ArraySpec | Sequence[Any]],
    title: str | None = None,
    x: str | ss.Range | None = None,
    x_column: ss.Column | None = None,
    provenance: Any = None,
    signers: Sequence[tuple[str, bytes]] = (),
) -> "Dataset":
    """A dataset of columns held in memory, written now as a CSV (with
    `ss.RecordingWriter`, into this process's scratch folder) and checked:
    `project.add_dataset(...)` adds it, a `Figure` that draws from it names it
    in `datasets=`, and `write_dataset(...)` saves it for other build steps.
    Every column has one length.

    `x` is what the rows are ordered along (doc/seriessource.md, 7.2): the
    name of one of `arrays`, whose values never decrease; or an `ss.Range`,
    evenly spaced with nothing written, in the column `x_column` (default
    `time`, of the type the range's start says; give `x_column` for a unit,
    `ss.Column("time", "double", unit="us")`); or None, rows only."""
    specs = {name: spec if isinstance(spec, ArraySpec) else array(spec) for name, spec in arrays.items()}
    if not specs:
        raise ValueError(f"dataset {id!r} has no columns")
    lengths = {len(spec.values) for spec in specs.values()}
    if len(lengths) != 1:
        raise ValueError(f"Dataset {id!r} arrays have different lengths: {sorted(lengths)}")
    columns = [spec.column(name) for name, spec in specs.items()]
    if x_column is not None:
        if not isinstance(x, ss.Range):
            raise ValueError(f"dataset {id!r}: x_column is the column of a range x; x={x!r} is not an ss.Range")
        columns.insert(0, x_column)
    path = scratch_path(id, ".csv")
    try:
        with ss.RecordingWriter(path, id=id, title=title, provenance=provenance_of(provenance),
                                sign=signer_callables(signers) or None) as out:
            out.table(id, columns=columns, x=x, x_name=None if x_column is None else x_column.name)
            out.write(id, {column.name: _write_values(column, spec.values)
                           for column, spec in zip(columns[x_column is not None:], specs.values())})
    except ss.Error as error:
        raise LimelightError(f"dataset {id!r}: {error}") from error
    return Dataset(out.spec, arrays=specs)


@dataclass(frozen=True)
class HdfArraySpec:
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


def hdf_array(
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
) -> HdfArraySpec:
    """One column of `hdf_dataset`: `dataset` as it stands, or `column` of it
    when it is 2-D (rows × columns). Left out, `dtype` is the dataset's own
    type (`double` for floats, `integer`, `natural`, `boolean`). `status`
    names an integer dataset (or `status_column` of a 2-D one) with a code per
    row, which `hdf_dataset`'s `status_codes` say the meaning of."""
    return HdfArraySpec(name=name, dataset=dataset, dtype=dtype, label=label, unit=unit, description=description,
                        nullable=nullable, column=column, status=status, status_column=status_column,
                        categories=categories)


def _hdf_dtype(path: Path, spec: HdfArraySpec) -> str:
    import h5py

    with h5py.File(path, "r") as handle:
        found = handle.get(spec.dataset)
        if not isinstance(found, h5py.Dataset):
            raise LimelightError(f"{path} has no dataset {spec.dataset}")
        if h5py.check_string_dtype(found.dtype) is not None:
            return "text"
        stored = found.dtype
    if spec.categories is not None:
        return "category"
    dtypes = {"f": "double", "i": "integer", "u": "natural", "b": "boolean"}
    if stored.kind not in dtypes:
        raise LimelightError(f"{path}: {spec.dataset} holds {stored} values; give hdf_array its dtype")
    return dtypes[stored.kind]


def hdf_dataset(
    *,
    id: str,
    hdf5_path: str | os.PathLike[str] | None = None,
    y_arrays: Sequence[HdfArraySpec | tuple[str, str]],
    x: str | ss.Range | None = None,
    x_column: ss.Column | None = None,
    title: str | None = None,
    provenance: Any = None,
    signers: Sequence[tuple[str, bytes]] = (),
    status_codes: Sequence[ss.StatusCode] = (),
    url: str | None = None,
    sha256: str | None = None,
    size_bytes: int | None = None,
) -> "Dataset":
    """A dataset of columns in an HDF5 file, described where the file is, and
    checked (block checks on every array): `project.add_dataset(...)` adds it.
    A package written as a folder names the file where it is; one written as
    a zip (or `LL bundle`d) holds a copy.

    With `url` the file is downloaded by readers from there: `hdf5_path` is a
    copy of it to check now, or, left out, the file is downloaded once
    (`ss.fetch`, asking nothing) to be checked; `sha256` and `size_bytes` are
    then the file's, as `ss.Url` needs them.

    `status_codes` (`ss.StatusCode`) say what the codes in the arrays'
    `status` datasets mean. `x` and `x_column` are as `csv_dataset`'s: `x`
    names one of `y_arrays`, or is an `ss.Range`."""
    arrays = [entry if isinstance(entry, HdfArraySpec) else hdf_array(*entry) for entry in y_arrays]
    if not arrays:
        raise ValueError(f"hdf dataset {id!r} has no arrays")
    remote: ss.Url | None = None
    if url is not None:
        if hdf5_path is not None:
            local = Path(hdf5_path)
            sha256 = sha256 or _file_sha256(local)
            size_bytes = local.stat().st_size if size_bytes is None else size_bytes
        if sha256 is None or size_bytes is None:
            raise ValueError(f"hdf dataset {id!r}: a url with no local copy needs its sha256 and size_bytes")
        remote = ss.Url(url, sha256, size_bytes)
        if hdf5_path is None:
            (downloaded,) = ss.fetch([remote])
            hdf5_path = downloaded
    if hdf5_path is None:
        raise ValueError(f"hdf dataset {id!r}: give hdf5_path, or a url")
    path = Path(os.path.abspath(hdf5_path))
    try:
        columns = [ss.Column(spec.name, spec.dtype or _hdf_dtype(path, spec), label=spec.label, unit=spec.unit,
                             description=spec.description, nullable=spec.nullable, categories=spec.categories)
                   for spec in arrays]
        files: dict[str, Any] = {spec.name: ss.Hdf5(path, spec.dataset, column=spec.column) for spec in arrays}
        if isinstance(x, ss.Range):
            column = x_column if x_column is not None else ss.Column("time", _range_type(x))
            columns.insert(0, column)
            files = {column.name: x, **files}
            x = column.name
        elif x_column is not None:
            raise ValueError(f"hdf dataset {id!r}: x_column is the column of a range x; x={x!r} is not an ss.Range")
        part = ss.Part(
            arrays=files,
            status={spec.name: ss.Hdf5(path, spec.status, column=spec.status_column)
                    for spec in arrays if spec.status is not None} or None,
        )
        spec = ss.RecordingSpec(id, [ss.Table(id, columns, [part], x=x)], title=title,
                                provenance=provenance_of(provenance), status_codes=list(status_codes) or None).checked()
        if remote is not None:
            spec = _from_url(spec, remote)
        if signers:
            spec = replace(spec, signatures=[sign(spec.signing_digest()) for sign in signer_callables(signers)])
    except ss.Error as error:
        raise LimelightError(f"hdf dataset {id!r}: {error}") from error
    return Dataset(spec)


def _range_type(x: ss.Range) -> str:
    """The type of the column a range x is, as `RecordingWriter.table` gives it."""
    if re.match(r"^\d{4}-\d{2}-\d{2}T", x.start):
        return "datetime"
    match = re.match(r"^\d+ (day|week|month|quarter|year)s?$", x.step)
    if match:
        return "date" if match.group(1) == "day" else "calendarPeriod"
    return "double"


def _from_url(spec: ss.RecordingSpec, remote: ss.Url) -> ss.RecordingSpec:
    """The spec, checked against a local copy of `remote`, reading `remote` instead."""
    tables = [replace(table, parts=[replace(part, arrays={name: array if isinstance(array, ss.Range)
                                                          else replace(array, file=remote)
                                                          for name, array in part.arrays.items()},
                                            status={name: replace(array, file=remote)
                                                    for name, array in part.status.items()} if part.status else None)
                                    for part in table.parts])
              for table in spec.tables]
    return replace(spec, tables=tables)


def _file_sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- a dataset ----------------------------------------------------------------

class ColumnValues(np.ndarray):
    """A column's values as a `Dataset` hands them out (`dataset[column]`):
    an ndarray that knows the dataset and column it is, so a figure plotting
    it refers to that dataset's column rather than copying it (`column_of`).
    It keeps its dataset alive, and nothing else keeps it: a slice or a
    result computed from it is a plain array of values."""

    dataset: "Dataset"
    column: str


class Dataset:
    """A dataset: a seriessource `RecordingSpec` (`spec`), with its values
    to hand.

    `path` is the `.ssrec` it was read from (`read_dataset`), for a dataset
    shared between build steps, which a figure refers to rather than holds;
    None for one this script made. `dataset[column]` is a column's values,
    read once, as seriessource's types (float64, int64, datetime64, ...).
    """

    def __init__(self, spec: ss.RecordingSpec, *, path: Path | None = None,
                 arrays: Mapping[str, ArraySpec] | None = None) -> None:
        if not isinstance(spec, ss.RecordingSpec):
            raise TypeError(f"a dataset is a seriessource RecordingSpec, not {type(spec).__name__}")
        self.spec = spec
        self.path = path
        # The values a csv_dataset was made from, so a captured figure can add columns to it.
        self.arrays = dict(arrays) if arrays is not None else None
        self._values: dict[str, np.ndarray] = {}
        self._data_sha256: str | None = None

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def title(self) -> str | None:
        return self.spec.title

    @property
    def columns(self) -> list[str]:
        return [column.name for table in self.spec.tables for column in table.columns]

    def column(self, name: str) -> ss.Column:
        return self.spec.column(name)

    def dtype(self, name: str) -> str:
        return self.spec.column(name).dtype

    @property
    def data_sha256(self) -> str:
        """The recording's `dataSha256`: what its values are, never where."""
        if self._data_sha256 is None:
            self._data_sha256 = self.spec.identity()
        return self._data_sha256

    def __contains__(self, column: object) -> bool:
        return column in self.columns

    def __getitem__(self, column: str) -> np.ndarray:
        values = self._values.get(column)
        if values is None:
            if column not in self.columns:
                raise KeyError(f"dataset {self.id!r} has no column {column!r}; it has {', '.join(self.columns)}")
            values = read_table(self.spec, [column]).values[column].view(ColumnValues)
            values.setflags(write=False)
            values.dataset, values.column = self, column
            self._values[column] = values
        return values

    def __repr__(self) -> str:
        where = f" from {self.path}" if self.path is not None else ""
        return f"<Dataset {self.id!r}{where}: {', '.join(self.columns)}>"


def column_of(values: Any) -> tuple[Dataset, str] | None:
    """The dataset and column `values` is, if a `Dataset` handed it out."""
    if type(values) is not ColumnValues or not hasattr(values, "dataset"):
        return None
    return values.dataset, values.column


def as_dataset(value: Any) -> Dataset:
    """A `Dataset`, a `RecordingSpec` (checked, if it is not), or the path of an `.ssrec`, as a Dataset."""
    if isinstance(value, Dataset):
        return value
    if isinstance(value, ss.RecordingSpec):
        # A package's arrays are all checked: one that is not yet is checked
        # against its files as they are now (what the script drew).
        try:
            require_checked(value, f"recording {value.id!r}")
        except ss.SpecError:
            value = value.checked()
        return Dataset(value)
    if isinstance(value, (str, os.PathLike)):
        return read_dataset(value)
    raise TypeError(f"a dataset is a limelight Dataset, a seriessource RecordingSpec or an .ssrec path, not "
                    f"{type(value).__name__}")


def read_dataset(path: str | os.PathLike[str]) -> Dataset:
    """The dataset saved at `path` (an `.ssrec`, or an HDF5 file holding its
    own spec), for a build step to plot: every array must have block checks,
    which may name files anywhere (`confine="checked"`)."""
    path = Path(os.path.abspath(path))
    return Dataset(load_spec(path, confine="checked", what=str(path)), path=path)


def write_dataset(dataset: Dataset | ss.RecordingSpec, path: str | os.PathLike[str], *, overwrite: bool = False) -> Path:
    """Saves `dataset` as the `.ssrec` `path`, for other build steps to read
    (`read_dataset`) and a report to add: the files the writer API wrote are
    copied beside it (`<stem>.csv`); a file the script named stays where it
    is, named relative to `path`. Returns `path`."""
    dataset = as_dataset(dataset)
    target = Path(path)
    if target.suffix != ".ssrec":
        raise ValueError(f"{target}: a dataset is saved as an .ssrec")
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
    save_dataset(dataset.spec, target.parent, target.stem, bundle=False)
    return target


def require_checked(spec: ss.RecordingSpec, what: str) -> None:
    """Every array of a package has block checks (doc/seriessource.md, 15.2)."""
    for table in spec.tables:
        for number, part in enumerate(table.parts):
            for kind, name, array in part.all_arrays():
                if array.check is None:
                    raise ss.SpecError(f"{what}: table {table.name!r}, part {number}, {kind}[{name!r}] has no block "
                                       "checks; a package's arrays are all checked (spec.checked())")


# --- files --------------------------------------------------------------------


def save_dataset(spec: ss.RecordingSpec, folder: str | os.PathLike[str], stem: str, *,
                 bundle: bool) -> ss.RecordingSpec:
    """Saves `spec` as `<folder>/<stem>.ssrec` and returns the spec saved.
    With `bundle`, or when it reads a file the writer API wrote to the
    scratch folder, its files are copied beside it by `ss.bundle`, which
    verifies every copy against the spec's checks before naming it: each
    `<stem><suffix>`, or `<stem>-<n><suffix>` when it reads several.
    Otherwise it names its files where they are. A `url` stays a url: a
    spec reading urls and files that must be copied raises."""
    folder = Path(os.path.abspath(folder))
    target = folder / f"{stem}.ssrec"
    files = spec.files()
    if not files or not (bundle or any(_in_scratch(path) for path in files)):
        folder.mkdir(parents=True, exist_ok=True)
        spec.save(target)
        return spec
    if spec.urls():
        raise LimelightError(f"dataset {spec.id!r} reads urls and files on this computer, so it cannot be "
                             "bundled: its files are copied in, its urls left where they are, one or the other")
    staging = folder / f".{stem}.bundling"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        try:
            bundled = ss.bundle(spec, staging, stem)
        except ss.Error as error:
            raise LimelightError(f"dataset {spec.id!r}: {error}") from error
        copies = bundled.files()
        names = {copy: folder / (f"{stem}{Path(copy).suffix}" if len(copies) == 1 else
                                 f"{stem}-{number}{Path(copy).suffix}")
                 for number, copy in enumerate(copies)}
        for copy, final in names.items():
            os.replace(copy, final)
        saved = bundled.relocated(names)
        saved.save(target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return saved


def load_spec(path: Path, *, confine: bool | str, what: str) -> ss.RecordingSpec:
    """A package's `.ssrec`, loaded confined and required to be checked."""
    try:
        spec = ss.load(path, confine=confine)
    except ss.Error as error:
        raise LimelightError(f"{what}: {error}") from error
    if not isinstance(spec, ss.RecordingSpec):
        raise LimelightError(f"{what} holds a {type(spec).__name__}, not a recording")
    try:
        require_checked(spec, what)
    except ss.SpecError as error:
        raise LimelightError(str(error)) from error
    return spec


# --- reading ------------------------------------------------------------------


@dataclass
class TableData:
    """Columns of one table, read whole: `values` and `status` by column (as
    seriessource's types; status None for a column without), `x` each row's
    place on the table's axis (`lightspeed.axis_x`: days since 1970 for `utc`
    and `dates`, the numbers for `elapsed <unit>` and `number`, positions for
    a table without x), and `breaks` the rows a line does not join to the
    row before (where a part does not join the part before, 7.3)."""

    table: ss.Table
    rows: int
    values: dict[str, np.ndarray]
    status: dict[str, np.ndarray | None]
    x: np.ndarray | None
    breaks: list[int] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return ss.axis_kind(self.table)

    def coordinates(self, name: str) -> list[float | None]:
        """Column `name` placed on an axis: the table's x column as lightspeed
        places it (`x`, so read with `x=True`), any other as `column_coordinates`."""
        if name == self.table.x:
            assert self.x is not None, "read the table with x=True"
            return [value if math.isfinite(value) else None for value in self.x.tolist()]
        column = self.table.columns[name]
        if column.time_zone is not None or column.render_anchor not in (None, "periodStart"):
            raise LimelightError(f"column {name!r} places its periods by its time zone or render anchor, which only "
                                 "the table's x column does: make it the table's x")
        if column.dtype == "calendarPeriod":
            return month_ordinals(self.values[name], name)
        return column_coordinates(self.values[name])


def table_of(spec: ss.RecordingSpec, columns: Sequence[str], what: str = "") -> ss.Table:
    """The one table holding every column of `columns`, which an artist pairs."""
    tables = []
    for name in columns:
        try:
            table = spec.table_of(name)
        except KeyError:
            raise LimelightError(f"{what}dataset {spec.id!r} has no column {name!r}") from None
        if table not in tables:
            tables.append(table)
    if len(tables) != 1:
        raise LimelightError(f"{what}columns {', '.join(map(repr, columns))} of dataset {spec.id!r} are in "
                             f"tables {', '.join(repr(t.name) for t in tables)}; columns drawn together are in one table")
    return tables[0]


def table_rows(table: ss.Table) -> int:
    """How many rows a table has: the sum of its parts' `rowCount`s, which a
    checked spec, and so every dataset of a package, has."""
    if any(part.row_count is None for part in table.parts):
        raise LimelightError(f"table {table.name!r} has a part with no rowCount: its spec was not checked")
    return sum(part.row_count for part in table.parts)


def read_table(spec: ss.RecordingSpec, columns: Sequence[str], *, x: bool = False, limit: int | None = None,
               max_rows: int | None = None, what: str = "") -> TableData:
    """Reads `columns` of one table of `spec` (and with `x`, each row's place
    on its axis), the first `limit` rows or all; more than `max_rows` rows
    raises."""
    import lightspeed

    table = table_of(spec, columns, what) if columns else spec.tables[0]
    want = list(dict.fromkeys(columns))
    pieces: dict[str, list[np.ndarray]] = {name: [] for name in want}
    status_pieces: dict[str, list[np.ndarray]] = {name: [] for name in want}
    has_status: dict[str, bool] = {name: False for name in want}
    x_pieces: list[np.ndarray] = []
    breaks: list[int] = []
    rows = 0
    with spec.open() as recording:
        parts = list(recording.table(table.name).parts())
        total = sum(part.row_count for part in parts)
        if max_rows is not None and total > max_rows:
            raise LimelightError(
                f"{what}dataset {spec.id!r} has {total:,} rows in table {table.name!r}, more than the "
                f"{max_rows:,} a line, scatter or stem artist reads whole: draw it as a timeSeries artist")
        for part in parts:
            count = part.row_count if limit is None else min(part.row_count, limit - rows)
            if count <= 0:
                break
            if rows and not part.joins_previous:
                breaks.append(rows)
            for name in want:
                pieces[name].append(part.arrays[name].read_range(0, count))
                codes = part.status.get(name) if name in part.status else None
                if codes is not None:
                    has_status[name] = True
                    status_pieces[name].append(codes.read_range(0, count))
                else:
                    status_pieces[name].append(np.zeros(count, dtype=np.int64))
            if x:
                x_pieces.append(lightspeed.axis_x(part, 0, count))
            rows += count
    values = {name: _joined(pieces[name], table.columns[name]) for name in want}
    status = {name: (np.concatenate(status_pieces[name]) if has_status[name] else None) for name in want}
    for name in want:
        values[name] = blank_invalid(spec, values[name], status[name])
    x_values = (np.concatenate(x_pieces) if x_pieces else np.array([], dtype=float)) if x else None
    return TableData(table=table, rows=rows, values=values, status=status, x=x_values, breaks=breaks)


def _joined(pieces: list[np.ndarray], column: ss.Column) -> np.ndarray:
    if pieces:
        return np.concatenate(pieces) if len(pieces) > 1 else pieces[0]
    if column.dtype in ("text", "calendarPeriod") or (column.dtype == "category" and column.categories is None):
        return np.array([], dtype=object)
    return np.array([], dtype=np.float64)


def blank_invalid(spec: ss.RecordingSpec, values: np.ndarray, codes: np.ndarray | None) -> np.ndarray:
    """The values with each row whose status code (`codes`, None for a
    column without) is not a valid one made no value."""
    if codes is None or not spec.status_codes:
        return values
    valid = [code.code for code in spec.status_codes if code.meaning == "valid"]
    missing = ~np.isin(codes, valid)
    if not missing.any():
        return values
    if values.dtype.kind == "M":
        out = values.copy()
        out[missing] = np.datetime64("NaT")
        return out
    if values.dtype.kind in "iub":
        out = values.astype(np.float64)
    elif values.dtype.kind == "O":
        out = values.copy()
        out[missing] = None
        return out
    else:
        out = values.copy()
    out[missing] = np.nan
    return out


def column_coordinates(values: np.ndarray) -> list[float | None]:
    """A column's values as x or y coordinates, as lightspeed places them
    (`lightspeed.axis_x`): numbers as floats, dates and date-times as days
    since 1970-01-01 UTC (a date at its start); no value as None. What an
    axis may place is the format's rule, checked by pfig."""
    if values.dtype.kind in "iub":
        return [float(value) for value in values.tolist()]
    if values.dtype.kind == "f":
        return [value if math.isfinite(value) else None for value in values.tolist()]
    if values.dtype.kind == "M":
        unit, per_day = ("D", 1) if np.datetime_data(values.dtype)[0] == "D" else ("ns", 86_400e9)
        counts = values.astype(f"datetime64[{unit}]").view(np.int64)
        missing = counts == np.iinfo(np.int64).min
        days = counts / per_day
        return [None if gone else float(value) for value, gone in zip(days.tolist(), missing.tolist())]
    raise LimelightError(f"values of type {values.dtype} are not placed on an axis: only numbers, dates and times are")


_MONTH = re.compile(r"(\d{4})-(\d\d)")


def month_ordinals(values: Sequence[Any], name: str) -> list[float | None]:
    """A column of calendar months ("2024-01") placed as a monthly calendar
    axis places them: months since January 1970. Other periods are placed
    only as a table's x column."""
    placed: list[float | None] = []
    for value in values:
        if value is None:
            placed.append(None)
            continue
        found = _MONTH.fullmatch(str(value))
        if found is None:
            raise LimelightError(f"column {name!r} holds the period {value!r}: a column of periods other than the "
                                 "table's x is placed only when it holds months (2024-01)")
        placed.append(float((int(found.group(1)) - 1970) * 12 + int(found.group(2)) - 1))
    return placed


def python_values(values: np.ndarray) -> list[Any]:
    """Values as Python's: floats (NaN as None), ints, bools, strings,
    `date`s and aware `datetime`s (NaT as None)."""
    if values.dtype.kind == "f":
        return [None if math.isnan(value) else value for value in values.tolist()]
    if values.dtype.kind == "M":
        unit = np.datetime_data(values.dtype)[0]
        if unit == "D":
            return [None if np.isnat(value) else value.astype(object) for value in values]
        out = []
        for value in values.astype("datetime64[ns]").view(np.int64).tolist():
            if value == np.iinfo(np.int64).min:
                out.append(None)
            else:
                seconds, nanoseconds = divmod(value, 1_000_000_000)
                out.append(_datetime.datetime.fromtimestamp(seconds, _datetime.timezone.utc)
                           + _datetime.timedelta(microseconds=nanoseconds // 1000))
        return out
    return values.tolist()


def column_cells(values: np.ndarray, column: ss.Column) -> list[Any]:
    """A column's values as a reader sees them: booleans as booleans, a
    category held as codes as its labels, the rest as `python_values`."""
    cells = python_values(values)
    if column.dtype in ("integer", "natural") and values.dtype.kind == "f":
        return [None if cell is None else int(cell) for cell in cells]
    if column.dtype == "boolean":
        return [None if cell is None else bool(cell) for cell in cells]
    if column.categories is not None:
        return [None if cell is None else column.categories.get(int(cell), str(cell)) for cell in cells]
    return cells


# --- signatures ---------------------------------------------------------------


__all__ = [
    "ArraySpec", "Dataset", "HdfArraySpec", "MAX_ARTIST_ROWS", "TableData", "array", "as_dataset",
    "column_cells", "column_of", "csv_dataset", "hdf_array", "hdf_dataset", "load_spec", "place", "python_values",
    "read_dataset", "read_table", "table_of", "write_dataset",
]

