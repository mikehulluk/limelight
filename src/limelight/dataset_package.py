"""Dataset packages: one dataset, compiled, in a file of its own (`.llds`, `.lldsf`, `.lldsf.local`).

Data several figures share is written once, by the step that makes it, as a
dataset package; each figure script reads it and plots its columns, and the
report adds it with `LimelightProject.add_dataset_package` before the figures
(doc/design/dataset-packages.md).

Like a project, a dataset package comes as a zip (`.llds`), a folder
(`.lldsf`), or a folder that names an HDF5 file on this computer rather than
holding it (`.lldsf.local`). It holds:

- `manifest.json`: the format and its version, the dataset's id and kind,
  each data file it holds with its SHA-256 and size, any local file it names,
  and two digests: `contentSha256`, the package's identity, which changes with
  any edit; and `dataSha256`, over only what a figure plotted from it depends
  on - its id, index, column names and types, and data;
- `spec.json`: the dataset's definition (a `Dataset` or an `HdfDataset`),
  encoded as a figure package's spec is;
- the data, at the dataset's `path`.

Reading one checks it as a figure package is checked (package_io). Writing the
same dataset twice writes the same bytes.
"""

from __future__ import annotations

import contextlib
import csv
import dataclasses
import hashlib
import io
import os
from pathlib import Path, PurePath
from typing import Any, Iterator

import numpy as np

from . import package_io as _io
from .package_io import MANIFEST, SPEC, Container, PackageError
from .writer import Dataset, HdfDataset

FORMAT = "limelight-dataset-package"
FORMAT_VERSION = 1
ZIP_SUFFIX = ".llds"
FOLDER_SUFFIX = ".lldsf"
LOCAL_FOLDER_SUFFIX = ".lldsf.local"
SUFFIXES = (LOCAL_FOLDER_SUFFIX, FOLDER_SUFFIX, ZIP_SUFFIX)
_RESERVED = {MANIFEST, SPEC}


class DatasetPackageError(PackageError):
    """A dataset package cannot be written, or is not one that can be read."""


@contextlib.contextmanager
def _dataset_errors() -> Iterator[None]:
    try:
        yield
    except DatasetPackageError:
        raise
    except PackageError as error:
        raise DatasetPackageError(str(error)) from None


def package_kind(path: str | os.PathLike[str]) -> str:
    """"zip", "folder" or "local" from a dataset package's name; DatasetPackageError for any other name."""
    name = PurePath(path).name
    if name.endswith(LOCAL_FOLDER_SUFFIX):
        return "local"
    if name.endswith(FOLDER_SUFFIX):
        return "folder"
    if name.endswith(ZIP_SUFFIX):
        return "zip"
    raise DatasetPackageError(
        f"{name}: a dataset package is named *{ZIP_SUFFIX}, *{FOLDER_SUFFIX} or *{LOCAL_FOLDER_SUFFIX}"
    )


# --- the two digests --------------------------------------------------------


def _file_digests(files: list[dict[str, Any]], local_files: list[dict[str, Any]], source: Dataset | HdfDataset) -> list[str]:
    """The data's digests, wherever it is: held, local, or (a remote source) at its URL."""
    digests = [f"{entry['sha256']}:{entry['sizeBytes']}" for entry in [*files, *local_files]]
    if isinstance(source, HdfDataset) and source.url is not None:
        digests.append(f"{source.sha256}:{source.size_bytes}")
    return sorted(digests)


def _content_sha256(spec_bytes: bytes, file_digests: list[str]) -> str:
    digest = hashlib.sha256(spec_bytes)
    digest.update(b"\0" + "\n".join(file_digests).encode("utf-8"))
    return digest.hexdigest()


def _columns(source: Dataset | HdfDataset) -> list[tuple[str, str]]:
    if isinstance(source, HdfDataset):
        return [(spec.name, spec.dtype) for spec in source.y_arrays]
    return [(name, spec.dtype or "text") for name, spec in source.arrays.items()]


def data_sha256(source: Dataset | HdfDataset, file_digests: list[str]) -> str:
    """What a figure plotted from `source` depends on: not its title, labels, units, provenance or signatures."""
    identity = {
        "id": source.id,
        "kind": "hdf" if isinstance(source, HdfDataset) else "csv",
        "index": _io.encode(source.index),
        "columns": [list(column) for column in _columns(source)],
        "data": file_digests,
    }
    return hashlib.sha256(_io.json_bytes(identity)).hexdigest()


# --- writing ----------------------------------------------------------------


def write_dataset_package(
    source: Dataset | HdfDataset,
    path: str | os.PathLike[str],
    *,
    overwrite: bool = False,
    _copy_local: bool = False,
) -> Path:
    """Write the dataset `source` (from `csv_dataset` or `hdf_dataset`) as the dataset package `path`; return `path`.

    A `.lldsf.local` folder names the source's local HDF5 file rather than
    holding it, so it is for an `hdf_dataset(local_path=...)` only; a `.llds`
    zip copies a local file in. A CSV dataset has no file to name, so it is
    written as a `.lldsf` or `.llds`.
    """
    target = Path(path)
    kind = package_kind(target)
    if not isinstance(source, (Dataset, HdfDataset)):
        raise TypeError(f"a dataset package holds a csv_dataset or an hdf_dataset, not a {type(source).__name__}")
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
    is_local = isinstance(source, HdfDataset) and source.local_path is not None
    if kind == "local" and not is_local:
        raise DatasetPackageError(
            f"{target.name}: a *{LOCAL_FOLDER_SUFFIX} folder names a local HDF5 file, and dataset "
            f"{source.id!r} has none; write it as a *{FOLDER_SUFFIX} folder or a *{ZIP_SUFFIX} zip"
        )
    if kind == "folder" and is_local and not _copy_local:
        raise DatasetPackageError(
            f"{target.name}: dataset {source.id!r} references a local file, so write it as a "
            f"*{LOCAL_FOLDER_SUFFIX} folder, or as a *{ZIP_SUFFIX} zip to copy it in (or bundle the .local folder)"
        )

    with _dataset_errors():
        packed = _io.pack_data(
            [source] if isinstance(source, Dataset) else [],
            [source] if isinstance(source, HdfDataset) else [],
            keep_local=kind == "local",
            package_folder=Path(os.path.abspath(target.parent)),
            reserved=_RESERVED,
        )
        stripped = [*packed.datasets, *packed.hdf_datasets][0]
        spec_bytes = _io.json_bytes({"dataset": _io.encode(stripped)})
        digests = _file_digests(packed.files, packed.local_files, source)
        manifest = {
            "format": FORMAT,
            "formatVersion": FORMAT_VERSION,
            "datasetId": source.id,
            "kind": "hdf" if isinstance(source, HdfDataset) else "csv",
            "files": packed.files,
            "localFiles": packed.local_files,
            "contentSha256": _content_sha256(spec_bytes, digests),
            "dataSha256": data_sha256(source, digests),
        }
        members = dict(packed.members)
        members[MANIFEST] = _io.json_bytes(manifest)
        members[SPEC] = spec_bytes
        _io.replace_with(target, members, as_zip=kind == "zip", overwrite=overwrite)
    return target


def bundle_dataset_package(path: str | os.PathLike[str], output: str | os.PathLike[str] | None = None, *, overwrite: bool = False) -> Path:
    """The `.lldsf.local` folder at `path` with its local file copied in - a `.lldsf` (the default)
    or `.llds` - or the `.lldsf` folder at `path` as a `.llds` zip (the default) or another folder."""
    source_path = Path(path)
    kind = package_kind(source_path)
    if kind == "zip" or not source_path.is_dir():
        raise DatasetPackageError(
            f"{source_path}: only a *{LOCAL_FOLDER_SUFFIX} or *{FOLDER_SUFFIX} folder can be bundled"
        )
    if output is not None:
        target = Path(output)
    elif kind == "local":
        target = source_path.with_name(source_path.name[: -len(".local")])
    else:
        target = source_path.with_name(source_path.name[: -len(FOLDER_SUFFIX)] + ZIP_SUFFIX)
    if target.resolve() == source_path.resolve():
        raise DatasetPackageError(f"{target}: a package cannot be bundled onto itself")
    if package_kind(target) == "local":
        raise DatasetPackageError(f"{target}: a bundled dataset package is a *{FOLDER_SUFFIX} folder or a *{ZIP_SUFFIX} zip")
    package = read_dataset_package(source_path)
    return write_dataset_package(package.dataset, target, overwrite=overwrite, _copy_local=True)


# --- reading ----------------------------------------------------------------


# Every column a dataset package has handed out, by the array's id, with the
# array itself (which keeps the id from being reused), its package and name:
# how capture knows an array it is given is a package's column.
_HANDED_OUT: dict[int, tuple[np.ndarray, "DatasetPackage", str]] = {}


# The datasets packages were read into, by id, the same way: how `ax.series`
# knows a source it is given is a package's.
_SOURCES: dict[int, tuple[Any, "DatasetPackage"]] = {}


def package_of_source(source: Any) -> "DatasetPackage | None":
    """The dataset package `source` (a `package.source`) came from; None for any other source."""
    entry = _SOURCES.get(id(source))
    return entry[1] if entry is not None and entry[0] is source else None


def column_of(values: Any) -> tuple["DatasetPackage", str] | None:
    """The dataset package and column `values` is, if it is one a package handed out; else None."""
    entry = _HANDED_OUT.get(id(values))
    if entry is None or entry[0] is not values:
        return None
    return entry[1], entry[2]


class DatasetPackage:
    """A dataset package as read. `package[column]` is a column as a numpy array."""

    def __init__(self, path: Path, dataset: Dataset | HdfDataset, content_sha256: str, data_sha256: str) -> None:
        self.path = path
        self.dataset = dataset
        self.content_sha256 = content_sha256
        self.data_sha256 = data_sha256
        self._columns: dict[str, np.ndarray] = {}
        _SOURCES[id(dataset)] = (dataset, self)

    @property
    def id(self) -> str:
        return self.dataset.id

    @property
    def source(self) -> Dataset | HdfDataset:
        """The dataset itself: for an HDF5 one, what `ax.series(package.source, column)` plots."""
        return self.dataset

    def columns(self) -> list[str]:
        return [name for name, _ in _columns(self.dataset)]

    def dtype(self, column: str) -> str:
        for name, dtype in _columns(self.dataset):
            if name == column:
                return dtype
        raise KeyError(column)

    def __contains__(self, column: object) -> bool:
        return column in self.columns()

    def __getitem__(self, column: str) -> np.ndarray:
        """The column, read-only, typed as its schema says; the same array every time."""
        cached = self._columns.get(column)
        if cached is not None:
            return cached
        if column not in self:
            raise KeyError(f"dataset {self.id!r} has no column {column!r}; it has {', '.join(self.columns())}")
        values = _read_hdf_column(self.dataset, column) if isinstance(self.dataset, HdfDataset) else _read_csv_column(self.dataset, column)
        values.setflags(write=False)
        self._columns[column] = values
        _HANDED_OUT[id(values)] = (values, self, column)
        return values

    def __repr__(self) -> str:
        return f"DatasetPackage({str(self.path)!r}, id={self.id!r}, columns={self.columns()!r})"


def _read_csv_column(dataset: Dataset, column: str) -> np.ndarray:
    rows = csv.reader(io.StringIO(dataset.csv_bytes().decode("utf-8"), newline=""))
    names = list(dataset.arrays)
    if dataset.header:
        header = next(rows, None)
        if header is not None:
            names = header
    try:
        position = names.index(column)
    except ValueError:
        raise DatasetPackageError(f"dataset {dataset.id!r}: its CSV has no column {column!r}") from None
    texts = [row[position] for row in rows]
    spec = dataset.arrays[column]
    return _typed(texts, spec.dtype or "text", bool(spec.nullable), f"dataset {dataset.id!r}, column {column!r}")


def _typed(texts: list[str], dtype: str, nullable: bool, what: str) -> np.ndarray:
    """CSV text as the values it was written from (writer._format_csv_value, in reverse)."""
    missing = [nullable and text == "" for text in texts]
    try:
        if dtype == "double":
            return np.array([np.nan if gap else float(text) for text, gap in zip(texts, missing)], dtype=float)
        if dtype in ("integer", "natural"):
            if any(missing):
                return np.array([np.nan if gap else float(int(text)) for text, gap in zip(texts, missing)], dtype=float)
            return np.array([int(text) for text in texts], dtype=np.int64)
        if dtype == "boolean":
            parsed = [None if gap else {"true": True, "false": False}[text] for text, gap in zip(texts, missing)]
            return np.array(parsed, dtype=object if any(missing) else bool)
        if dtype in ("date", "datetime") and not any(missing):
            try:
                return np.array(texts, dtype="datetime64")
            except ValueError:
                pass  # not text numpy reads as a date: handed out as the text
    except (ValueError, KeyError) as error:
        raise DatasetPackageError(f"{what}: {error}") from None
    return np.array([None if gap else text for text, gap in zip(texts, missing)], dtype=object)


def _read_hdf_column(source: HdfDataset, column: str) -> np.ndarray:
    import h5py

    if source.hdf5_source_path is None:
        raise DatasetPackageError(f"dataset {source.id!r} is remote: plot it with ax.series(package.source, {column!r})")
    spec = next(spec for spec in source.y_arrays if spec.name == column)
    with h5py.File(source.hdf5_source_path, "r") as handle:
        data = handle[spec.dataset]
        values = data[:, spec.column] if spec.column is not None else data[...]
    return np.array(values)


def read_dataset_package(path: str | os.PathLike[str]) -> DatasetPackage:
    """The dataset of the dataset package at `path`, every file checked."""
    package_path = Path(path)
    package_kind(package_path)
    with _dataset_errors():
        container = Container(package_path, "dataset package")
        try:
            return _read(package_path, container)
        finally:
            container.close()


def _read(package_path: Path, container: Container) -> DatasetPackage:
    manifest = _io.load_json(container, MANIFEST)
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise DatasetPackageError(f"{package_path}: {MANIFEST} is not a dataset package's")
    if manifest.get("formatVersion") != FORMAT_VERSION:
        raise DatasetPackageError(
            f"{package_path}: dataset package format version {manifest.get('formatVersion')!r}; "
            f"this Limelight reads version {FORMAT_VERSION}"
        )
    files = _io.file_entries(manifest, "files", package_path)
    local_entries = _io.file_entries(manifest, "localFiles", package_path)
    files_by_path = _io.held_entries(files, package_path, _RESERVED)

    spec_bytes = container.read(SPEC)
    spec = _io.load_json(container, SPEC)
    if not isinstance(spec, dict) or set(spec) != {"dataset"}:
        raise DatasetPackageError(f"{package_path}: {SPEC} is not a dataset package's")
    dataset = _io.decode(spec["dataset"])
    if not isinstance(dataset, (Dataset, HdfDataset)):
        raise DatasetPackageError(f"{package_path}: {SPEC} holds a {type(dataset).__name__}, not a dataset")
    if manifest.get("datasetId") != dataset.id:
        raise DatasetPackageError(f"{package_path}: the manifest and the spec name different datasets")
    if manifest.get("kind") != ("hdf" if isinstance(dataset, HdfDataset) else "csv"):
        raise DatasetPackageError(f"{package_path}: the manifest gives the wrong kind of dataset")

    datasets, hdf_datasets = _io.unpack_data(
        container,
        package_path,
        datasets=[dataset] if isinstance(dataset, Dataset) else [],
        hdf_datasets=[dataset] if isinstance(dataset, HdfDataset) else [],
        files_by_path=files_by_path,
        local_entries=local_entries,
        local_suffix=LOCAL_FOLDER_SUFFIX,
        reserved=_RESERVED,
    )
    if len(files_by_path) != len(files) or len(files) + len(local_entries) > 1:
        raise DatasetPackageError(f"{package_path}: a dataset package holds one data file")
    loaded = [*datasets, *hdf_datasets][0]

    digests = _file_digests(files, local_entries, loaded)
    content = _content_sha256(spec_bytes, digests)
    if manifest.get("contentSha256") != content:
        raise DatasetPackageError(f"{package_path}: contentSha256 does not match the package's spec and files")
    data = data_sha256(loaded, digests)
    if manifest.get("dataSha256") != data:
        raise DatasetPackageError(f"{package_path}: dataSha256 does not match the package's data")

    try:
        fragments = list(_io.dataset_fragments(datasets, hdf_datasets))
    except PackageError:
        raise
    except Exception as error:  # noqa: BLE001 - a value the writer refuses to render is a bad package
        raise DatasetPackageError(f"{package_path}: the package holds a value Limelight cannot write: {error}") from None
    for text, what in fragments:
        _io.check_no_imports(text, f"{package_path}: {what}")
    if isinstance(loaded, Dataset):
        loaded.sample_count()
    return DatasetPackage(package_path, loaded, content, data)


# --- adding one to a project ------------------------------------------------


@dataclasses.dataclass(frozen=True)
class AddedDatasetPackage:
    """What a project remembers of a dataset package it added."""

    path: Path
    content_sha256: str
    data_sha256: str


def add_dataset_package(project: Any, path: str | os.PathLike[str]) -> Dataset | HdfDataset:
    """See `LimelightProject.add_dataset_package`."""
    package = read_dataset_package(path)
    added = project.dataset_packages.get(package.id)
    if added is not None and added.content_sha256 == package.content_sha256:
        return next(item for item in [*project.datasets, *project.hdf_datasets] if item.id == package.id)
    if added is not None:
        raise ValueError(
            f"{path}: this project already has dataset {package.id!r}, from another dataset package ({added.path})"
        )
    if any(item.id == package.id for item in [*project.datasets, *project.hdf_datasets]):
        raise ValueError(f"{path}: this project already has a dataset {package.id!r}, declared by the project itself")
    if any(item.path == package.dataset.path for item in [*project.datasets, *project.hdf_datasets]):
        raise ValueError(f"{path}: this project already writes a file at {package.dataset.path!r}")
    project.add_dataset(package.dataset)
    project._record_dataset_package(package.id, AddedDatasetPackage(Path(path), package.content_sha256, package.data_sha256))
    return package.dataset


__all__ = [
    "DatasetPackage",
    "DatasetPackageError",
    "FOLDER_SUFFIX",
    "FORMAT_VERSION",
    "LOCAL_FOLDER_SUFFIX",
    "ZIP_SUFFIX",
    "add_dataset_package",
    "bundle_dataset_package",
    "column_of",
    "package_kind",
    "package_of_source",
    "read_dataset_package",
    "write_dataset_package",
]
