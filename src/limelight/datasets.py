"""Datasets: each a seriessource `RecordingSpec`, an `.ssrec` beside its files.

A package names its datasets by the paths of their `.ssrec` files
(`datasets = ["datasets/rig.ssrec"]` in `project.dhall`); each recording's
`id` is the name figures refer to it by (`rig['force']`). seriessource
reads, checks, writes and downloads them: this module is limelight's thin
layer over it.

- **Making one** (`csv_dataset`, `hdf_dataset`, `array`, `hdf_array`,
  `Index`): a CSV is written first, with `ss.RecordingWriter`, into a
  scratch folder for this process; an HDF5 file is described where it is.
  Either way the result is a checked spec wrapped in a `Dataset`.
- **Sharing one** between build steps: `write_dataset(dataset, path)` saves
  `path` (an `.ssrec`) with the dataset's scratch files beside it, and
  `read_dataset(path)` loads it. A figure that plots a dataset read this way
  refers to it, by id and `dataSha256`, rather than holding a copy.
- **Reading one**: `read_table` gives columns as seriessource's types, each
  table's index as x in lightspeed's axis coordinates
  (`lightspeed.axis_kind`), and where a line breaks (`joins_previous`).
- **Packaging one**: `place` copies a spec's files beside its `.ssrec` in
  a package, a growing file only up to the extent the spec checks.
"""

from __future__ import annotations

import atexit
import datetime as _datetime
import itertools
import math
import os
import shutil
import tempfile
import weakref
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import seriessource as ss

from .reader import LimelightError

# line, scatter and stem artists read their columns whole: above this many
# rows a column is drawn as a timeSeries artist (lightspeed), or refused.
MAX_ARTIST_ROWS = 1_000_000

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


# --- the index constructors ---------------------------------------------------


class Index:
    """The index of a dataset's table: what row n means. Each constructor
    gives a seriessource index (section 7.2 of doc/seriessource.md)."""

    @staticmethod
    def no_index() -> ss.NoIndex:
        """Rows by position: 0, 1, 2, ..."""
        return ss.NoIndex()

    @staticmethod
    def regular_time(step: str, *, start: Any = None) -> ss.RegularTime:
        """Row n at `start` + n × `step` (`"2500 us"`, `"1/3 s"`). `start` is a
        moment (`"2026-12-18T09:00:00Z"`, or an aware `datetime`), drawn on a
        UTC axis; left out, time is elapsed from `"0 <unit of step>"` and drawn
        as numbers in that unit."""
        return ss.RegularTime(start=_start(start, step), step=step)

    @staticmethod
    def regular_int(start: int = 0, step: int = 1, unit: str | None = None) -> ss.RegularInt:
        return ss.RegularInt(start=start, step=step, unit=unit)

    @staticmethod
    def regular_float(start: float | str, step: float | str, unit: str | None = None) -> ss.RegularFloat:
        """Row n at `start` + n × `step`. A float is taken exactly, as the
        decimal it is."""
        return ss.RegularFloat(start=_exact_decimal(start), step=_exact_decimal(step), unit=unit)

    @staticmethod
    def regular_calendar(start: str, step: int = 1, *, render_anchor: str | None = None,
                         time_zone: str | None = None) -> ss.RegularCalendar:
        """One row per calendar period from `start` (`"2024-01"` a month,
        `"2024-01-15"` a day, `"2024-W03"`, `"2024-Q1"`, `"2024"`), `step`
        periods apart."""
        unit = _period_unit(start)
        return ss.RegularCalendar(start=start, step=f"{step} {unit}", render_anchor=render_anchor, time_zone=time_zone)

    @staticmethod
    def irregular_index_time(coordinate_array: str, *, unit: str | None = None, start: Any = None,
                             gap_over: str | None = None) -> ss.IrregularTime:
        """Times from a column: `datetime`s, or numbers in `unit` counted from
        `start` (a moment, or elapsed from `"0 <unit>"` when left out)."""
        if unit is not None:
            start = _start(start, f"1 {unit}")
        elif start is not None:
            raise ValueError("a column of datetimes holds its own times: give start= only with a unit")
        return ss.IrregularTime(column=coordinate_array, unit=unit, start=start, gap_over=gap_over)

    @staticmethod
    def irregular_index_calendar(coordinate_array: str, *, unit: str | None = None,
                                 render_anchor: str | None = None, time_zone: str | None = None) -> ss.IrregularCalendar:
        """Periods from a column: `calendarPeriod` text, or `date`s with the
        period `unit` they start."""
        return ss.IrregularCalendar(column=coordinate_array, unit=unit, render_anchor=render_anchor, time_zone=time_zone)

    @staticmethod
    def irregular_index_array(coordinate_array: str, unit: str | None = None) -> ss.IrregularArray:
        """Row n at the value of `coordinate_array` in row n, in any order."""
        return ss.IrregularArray(column=coordinate_array, unit=unit)


def _start(start: Any, step: str) -> str:
    if start is None:
        return f"0 {step.split()[-1]}"
    if isinstance(start, _datetime.datetime):
        if start.tzinfo is None:
            raise ValueError(f"{start} has no time zone: give an aware datetime, or a moment ending Z")
        utc = start.astimezone(_datetime.timezone.utc)
        text = utc.strftime("%Y-%m-%dT%H:%M:%S")
        if utc.microsecond:
            text += f".{utc.microsecond:06d}".rstrip("0")
        return text + "Z"
    if isinstance(start, np.datetime64):
        text = np.datetime_as_string(start.astype("datetime64[ns]"), unit="ns")
        return text.rstrip("0").rstrip(".") + "Z"
    return str(start)


def _exact_decimal(value: float | str) -> str:
    if isinstance(value, str):
        return value
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"a regular float index needs finite numbers, not {value!r}")
    text = format(Decimal(number), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _period_unit(start: str) -> str:
    if "-W" in start:
        return "week"
    if "-Q" in start:
        return "quarter"
    return {1: "year", 2: "month", 3: "day"}.get(start.count("-") + 1, "day")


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
    return value is None or (isinstance(value, float) and math.isnan(value))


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
    return "text"


def _write_values(column: ss.Column, values: Sequence[Any]) -> Any:
    """`values` as the writer takes them for `column`: no value is None, or NaN."""
    if column.dtype == "double":
        return np.array([math.nan if value is None else value for value in values], dtype=np.float64)
    if column.dtype == "boolean" and not column.is_nullable:
        return np.array(values, dtype=bool)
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
        "contentSha256": signature.content_sha256,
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
    index: Any = None,
    provenance: Any = None,
    signers: Sequence[tuple[str, bytes]] = (),
) -> "Dataset":
    """A dataset of columns held in memory, written now as a CSV (with
    `ss.RecordingWriter`, into this process's scratch folder) and checked:
    `project.add_dataset(...)` adds it, a `Figure` that draws from it names it
    in `datasets=`, and `write_dataset(...)` saves it for other build steps.
    Every column has one length; `index` is an `Index` constructor's
    (default `Index.no_index()`)."""
    specs = {name: spec if isinstance(spec, ArraySpec) else array(spec) for name, spec in arrays.items()}
    if not specs:
        raise ValueError(f"dataset {id!r} has no columns")
    lengths = {len(spec.values) for spec in specs.values()}
    if len(lengths) != 1:
        raise ValueError(f"Dataset {id!r} arrays have different lengths: {sorted(lengths)}")
    columns = [spec.column(name) for name, spec in specs.items()]
    path = scratch_path(id, ".csv")
    try:
        with ss.RecordingWriter(path, id=id, title=title, provenance=provenance_of(provenance),
                                sign=signer_callables(signers) or None) as out:
            out.table(id, time=index, columns=columns)
            out.write(id, {column.name: _write_values(column, spec.values) for column, spec in zip(columns, specs.values())})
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
        kind = found.dtype.kind
    if spec.categories is not None:
        return "category"
    return {"f": "double", "i": "integer", "u": "natural", "b": "boolean"}.get(kind, "double")


def hdf_dataset(
    *,
    id: str,
    hdf5_path: str | os.PathLike[str] | None = None,
    y_arrays: Sequence[HdfArraySpec | tuple[str, str]],
    index: Any = None,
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
    `status` datasets mean."""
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
        part = ss.Part(
            arrays={spec.name: ss.Hdf5(path, spec.dataset, column=spec.column) for spec in arrays},
            status={spec.name: ss.Hdf5(path, spec.status, column=spec.status_column)
                    for spec in arrays if spec.status is not None} or None,
        )
        spec = ss.RecordingSpec(id, [ss.Table(id, index if index is not None else ss.NoIndex(), columns, [part])],
                                title=title, provenance=provenance_of(provenance),
                                status_codes=list(status_codes) or None).checked()
        if remote is not None:
            spec = with_files(spec, {str(path): remote})
        if signers:
            spec = replace(spec, signatures=[sign(spec.signing_digest()) for sign in signer_callables(signers)])
    except ss.Error as error:
        raise LimelightError(f"hdf dataset {id!r}: {error}") from error
    return Dataset(spec)


def _file_sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- a dataset ----------------------------------------------------------------

# Arrays a Dataset handed out, by identity, so that a figure plotting one is
# known to plot that dataset's column (mpl_capture refers to it rather than
# copying it).
_handed_out: dict[int, tuple[weakref.ref, "Dataset", str]] = {}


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

    @property
    def index(self) -> Any:
        """The index of its first table."""
        return self.spec.tables[0].index

    def __contains__(self, column: object) -> bool:
        return column in self.columns

    def __getitem__(self, column: str) -> np.ndarray:
        values = self._values.get(column)
        if values is None:
            if column not in self.columns:
                raise KeyError(f"dataset {self.id!r} has no column {column!r}; it has {', '.join(self.columns)}")
            values = read_table(self.spec, [column]).values[column]
            values.setflags(write=False)
            self._values[column] = values
            _handed_out[id(values)] = (weakref.ref(values), self, column)
        return values

    def __repr__(self) -> str:
        where = f" from {self.path}" if self.path is not None else ""
        return f"<Dataset {self.id!r}{where}: {', '.join(self.columns)}>"


def column_of(values: Any) -> tuple[Dataset, str] | None:
    """The dataset and column `values` is, if a `Dataset` handed it out."""
    found = _handed_out.get(id(values))
    if found is None or found[0]() is not values:
        return None
    return found[1], found[2]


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
    try:
        spec = ss.load(path, confine="checked")
        if not isinstance(spec, ss.RecordingSpec):
            raise LimelightError(f"{path} holds a {type(spec).__name__}, not a recording")
        require_checked(spec, str(path))
    except ss.Error as error:
        raise LimelightError(f"{path}: {error}") from error
    return Dataset(spec, path=path)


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
    target.parent.mkdir(parents=True, exist_ok=True)
    spec = place(dataset.spec, target.parent, target.stem, bundle=False)
    spec.save(target)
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


def files_of(spec: ss.RecordingSpec) -> list[Any]:
    """Every file its arrays name, once each, in order: `ss.Path`s and `ss.Url`s."""
    found: dict[Any, None] = {}
    for table in spec.tables:
        for part in table.parts:
            for _kind, _name, array in part.all_arrays():
                found[array.file] = None
    return list(found)


def with_files(spec: ss.RecordingSpec, files: Mapping[str, Any]) -> ss.RecordingSpec:
    """The spec with the files of the paths `files` maps replaced (by an
    `ss.Path` or an `ss.Url`)."""

    def moved(array: Any) -> Any:
        if isinstance(array.file, ss.Path) and array.file.path in files:
            new = files[array.file.path]
            return replace(array, file=new if isinstance(new, ss.Url) else ss.Path(new))
        return array

    tables = []
    for table in spec.tables:
        parts = [replace(part, arrays={name: moved(a) for name, a in part.arrays.items()},
                         status={name: moved(a) for name, a in part.status.items()} if part.status else None)
                 for part in table.parts]
        tables.append(replace(table, parts=parts))
    return replace(spec, tables=tables)


def _extent_end(spec: ss.RecordingSpec, path: str) -> int | None:
    """The byte the spec's checks of `path` end at, if every array of it
    reads a byte range (a CSV or raw file); None to copy it whole."""
    ends = []
    for table in spec.tables:
        for part in table.parts:
            for _kind, _name, array in part.all_arrays():
                if isinstance(array.file, ss.Path) and array.file.path == path:
                    byte_range = getattr(array, "byte_range", None)
                    if byte_range is None:
                        return None
                    ends.append(byte_range[1])
    return max(ends) if ends else None


def copy_extent(source: Path, target: Path, end: int | None) -> None:
    """Copies `source` to `target`, only up to byte `end` when given."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if end is None:
        shutil.copyfile(source, target)
        return
    with source.open("rb") as reader, target.open("wb") as writer:
        remaining = end
        while remaining > 0:
            chunk = reader.read(min(remaining, 1 << 20))
            if not chunk:
                raise LimelightError(f"{source} is shorter than the {end} bytes its dataset checks")
            writer.write(chunk)
            remaining -= len(chunk)


def place(spec: ss.RecordingSpec, folder: Path, stem: str, *, bundle: bool,
          within: Path | None = None) -> ss.RecordingSpec:
    """The spec with its files beside `<folder>/<stem>.ssrec`: the writer
    API's scratch files always, and with `bundle` every file on this
    computer outside `within` (default `folder`), each copied only up to the
    extent the spec checks. A file is named `<stem><suffix>`, or
    `<stem>-<n><suffix>` when the spec has several. Files left where they
    are stay as they are."""
    folder = Path(os.path.abspath(folder))
    within = Path(os.path.abspath(within)) if within is not None else folder
    local = [file.path for file in files_of(spec) if isinstance(file, ss.Path)
             and (bundle or _in_scratch(file.path)) and not Path(file.path).is_relative_to(within)]
    moves: dict[str, str] = {}
    for number, path in enumerate(local):
        suffix = Path(path).suffix
        name = f"{stem}{suffix}" if len(local) == 1 else f"{stem}-{number}{suffix}"
        target = folder / name
        copy_extent(Path(path), target, _extent_end(spec, path))
        moves[path] = str(target)
    return with_files(spec, moves) if moves else spec


def outside(spec: ss.RecordingSpec, folder: Path) -> list[str]:
    """The files on this computer the spec names outside `folder`."""
    folder = Path(os.path.abspath(folder))
    return [file.path for file in files_of(spec) if isinstance(file, ss.Path)
            and not Path(file.path).is_relative_to(folder)]


def load_spec(path: Path, *, confine: bool | str, what: str) -> ss.RecordingSpec:
    """A package's `.ssrec`, loaded confined and required to be checked."""
    try:
        spec = ss.load(path, confine=confine)
    except ss.Error as error:
        raise LimelightError(f"{what}: {error}") from error
    if not isinstance(spec, ss.RecordingSpec):
        raise LimelightError(f"{what} is not a recording")
    try:
        require_checked(spec, what)
    except ss.SpecError as error:
        raise LimelightError(str(error)) from error
    return spec


# --- reading ------------------------------------------------------------------


@dataclass
class TableData:
    """Columns of one table, read whole: `values` and `status` by column (as
    seriessource's types; status None for a column without), `x` the index
    of each row in its axis's coordinates (`lightspeed.axis_kind(index)`:
    days since 1970 for `utc` and `dates`, numbers in the start's unit for
    `elapsed <unit>`, the numbers for `number`), and `breaks` the rows a
    line does not join to the row before (where a part does not join the
    part before, 7.3)."""

    table: ss.Table
    rows: int
    values: dict[str, np.ndarray]
    status: dict[str, np.ndarray | None]
    x: np.ndarray | None
    breaks: list[int] = field(default_factory=list)

    @property
    def kind(self) -> str:
        import lightspeed

        return lightspeed.axis_kind(self.table.index)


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


def table_rows(spec: ss.RecordingSpec, table: ss.Table) -> int:
    """How many rows a table has: its parts' `rowCount`s (a checked spec has
    them), else counted by opening its files."""
    counts = [part.known_count() for part in table.parts]
    if all(count is not None for count in counts):
        return sum(counts)
    with spec.open() as recording:
        return sum(part.row_count for part in recording.table(table.name).parts())


def read_table(spec: ss.RecordingSpec, columns: Sequence[str], *, x: bool = False, limit: int | None = None,
               max_rows: int | None = None, what: str = "") -> TableData:
    """Reads `columns` of one table of `spec` (and with `x`, its index), the
    first `limit` rows or all; more than `max_rows` rows raises."""
    table = table_of(spec, columns, what) if columns else spec.tables[0]
    index = table.index
    want = list(dict.fromkeys(columns))
    if x and index.column is not None and index.column not in want:
        want.append(index.column)
    pieces: dict[str, list[np.ndarray]] = {name: [] for name in want}
    status_pieces: dict[str, list[np.ndarray]] = {name: [] for name in want}
    has_status: dict[str, bool] = {name: False for name in want}
    x_pieces: list[np.ndarray] = []
    breaks: list[int] = []
    rows = 0
    with spec.open() as recording:
        reader = recording.table(table.name)
        parts = list(reader.parts())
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
                values = pieces[index.column][-1] if index.column is not None else None
                x_pieces.append(_part_x(index, part.index, count, values))
            rows += count
    values = {name: _joined(pieces[name], table.columns[name]) for name in want}
    status = {name: (np.concatenate(status_pieces[name]) if has_status[name] else None) for name in want}
    if any(has_status.values()) and spec.status_codes:
        valid = {code.code for code in spec.status_codes if code.meaning == "valid"}
        for name in want:
            if status[name] is not None:
                values[name] = _blank(values[name], ~np.isin(status[name], list(valid)))
    x_values = (np.concatenate(x_pieces) if x_pieces else np.array([], dtype=float)) if x else None
    return TableData(table=table, rows=rows, values={name: values[name] for name in want}, status=status,
                     x=x_values, breaks=breaks)


def _joined(pieces: list[np.ndarray], column: ss.Column) -> np.ndarray:
    if pieces:
        return np.concatenate(pieces) if len(pieces) > 1 else pieces[0]
    if column.dtype in ("text", "calendarPeriod") or (column.dtype == "category" and column.categories is None):
        return np.array([], dtype=object)
    return np.array([], dtype=np.float64)


def _blank(values: np.ndarray, missing: np.ndarray) -> np.ndarray:
    """The values with rows whose status is not valid made no value."""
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


def _part_x(index: Any, at: ss.PartIndex, count: int, column: np.ndarray | None) -> np.ndarray:
    """A part's rows' x, as lightspeed places them on the index's axis."""
    from lightspeed.recording import _calendar_days, _placement, _RegularCalendarX

    kind = index.kind
    x0, dx, zone = _placement(index, at)
    if kind in ("regularTime", "regularInt", "regularFloat", "none"):
        return x0 + np.arange(count, dtype=np.float64) * dx
    if kind == "regularCalendar":
        days = _RegularCalendarX(index, at, count).read_range(0, count)
        return _calendar_x(days, zone)
    if kind == "irregularCalendar":
        assert column is not None
        return _calendar_x(_calendar_days(column, index), zone)
    assert column is not None
    if kind == "irregularTime":
        numbers = column.view(np.int64) if column.dtype.kind == "M" else column
        return x0 + numbers.astype(np.float64) * dx
    return column  # irregularArray: the values, which the artist places (column_coordinates)


def _calendar_x(days: np.ndarray, zone: str | None) -> np.ndarray:
    if zone is None:
        return days.astype(np.float64)
    from lightspeed.pieces import _local_days_to_utc

    return np.asarray(_local_days_to_utc(days, zone), dtype=np.float64)


_EPOCH_ORDINAL = _datetime.date(1970, 1, 1).toordinal()


def column_coordinates(values: np.ndarray) -> list[float | None]:
    """A column's values as x or y coordinates: numbers as floats, dates as
    proleptic Gregorian day ordinals (`date.toordinal()`, which a CalendarDay
    axis draws), date-times as ordinals with the time as a fraction of the
    day, text that reads as a number or an ISO date as one; anything else,
    and no value, None."""
    if values.dtype.kind in "iub":
        return [float(value) for value in values.tolist()]
    if values.dtype.kind == "f":
        return [value if math.isfinite(value) else None for value in values.tolist()]
    if values.dtype.kind == "M":
        days = values.astype("datetime64[ns]").view(np.int64)
        missing = days == np.iinfo(np.int64).min
        ordinals = days / 86_400e9 + _EPOCH_ORDINAL
        return [None if gone else float(value) for value, gone in zip(ordinals.tolist(), missing.tolist())]
    return [_text_coordinate(value) for value in values.tolist()]


def _text_coordinate(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = None
    if number is not None:
        return number if math.isfinite(number) else None
    if not isinstance(value, str):
        return None
    try:
        return float(_datetime.date.fromisoformat(value).toordinal())
    except ValueError:
        try:
            return float(_datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).date().toordinal())
        except ValueError:
            return None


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
    "ArraySpec", "Dataset", "HdfArraySpec", "Index", "MAX_ARTIST_ROWS", "TableData", "array", "as_dataset",
    "column_cells", "column_of", "csv_dataset", "hdf_array", "hdf_dataset", "load_spec", "place", "python_values",
    "read_dataset", "read_table", "table_of", "write_dataset",
]

