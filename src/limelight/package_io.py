"""What figure packages and dataset packages share: their spec encoding, their
containers (a folder or a zip), how their data files are held, named and
checked, and how they are written to the same bytes every time.

A package may come from somewhere else, so everything read here is checked as
a project is: every held file's size and SHA-256, member paths that stay
inside the package, local files only in a folder opened under a `.local` name
and under the local-path rules (local_files), only the writer's own data
classes in a spec, and no Dhall fragment that imports anything, since a
package's fragments are spliced into the project's manifest.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterator, Sequence

import numpy as np

from . import writer as _writer
from .local_files import (
    LocalFile,
    LocalFileError,
    checked_local_file,
    file_sha256,
    is_network_path,
    manifest_path,
    require_regular_file,
)
from .reader import LimelightError
from .signing import DocumentSignature
from .writer import Dataset, HdfDataset

MANIFEST = "manifest.json"
SPEC = "spec.json"
# A fixed time for every zip entry, so the same package zips to the same bytes.
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
_CHUNK_BYTES = 1 << 20


class PackageError(LimelightError):
    """A package (figure or dataset) cannot be written, or is not one that can be read."""


# --- the spec's encoding ----------------------------------------------------


def allowed_classes() -> dict[str, type]:
    """The classes spec.json may name: the writer's data classes, and signatures."""
    classes = {
        name: value
        for name, value in vars(_writer).items()
        if isinstance(value, type) and dataclasses.is_dataclass(value) and value.__module__ == _writer.__name__
    }
    classes["DocumentSignature"] = DocumentSignature
    return classes


def encode(value: Any) -> Any:
    """`value` as JSON data, each object tagged with its class's name."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, np.generic):
        return encode(value.item())
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, tuple):
        return {"tuple": [encode(item) for item in value]}
    if isinstance(value, list):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise PackageError(f"cannot encode a dict with keys that are not text: {sorted(map(repr, value))}")
        # As pairs, in order: a dataset's columns are in the order its CSV
        # has them, and the JSON is written with its keys sorted.
        return {"dict": [[key, encode(item)] for key, item in value.items()]}
    cls = type(value)
    if dataclasses.is_dataclass(value) and allowed_classes().get(cls.__name__) is cls:
        return {
            "type": cls.__name__,
            "fields": {
                item.name: encode(getattr(value, item.name))
                for item in dataclasses.fields(value)
                if item.init and item.metadata.get("package", True)
            },
        }
    raise PackageError(f"cannot write a {cls.__name__} into a package")


def decode(data: Any, classes: dict[str, type] | None = None) -> Any:
    """The value `encode` wrote. Only the allowed classes are made, and only from their own fields."""
    classes = classes if classes is not None else allowed_classes()
    if data is None or isinstance(data, (bool, str, int, float)):
        return data
    if isinstance(data, list):
        return [decode(item, classes) for item in data]
    if not isinstance(data, dict):
        raise PackageError(f"spec.json holds a value of an unknown kind: {type(data).__name__}")
    if set(data) == {"tuple"} and isinstance(data["tuple"], list):
        return tuple(decode(item, classes) for item in data["tuple"])
    if set(data) == {"dict"} and isinstance(data["dict"], list):
        pairs = data["dict"]
        if not all(isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str) for pair in pairs):
            raise PackageError("spec.json holds a dict that is not a list of [text, value] pairs")
        if len({pair[0] for pair in pairs}) != len(pairs):
            raise PackageError("spec.json holds a dict with a key given twice")
        return {key: decode(item, classes) for key, item in pairs}
    if set(data) == {"type", "fields"} and isinstance(data["fields"], dict):
        cls = classes.get(data["type"]) if isinstance(data["type"], str) else None
        if cls is None:
            raise PackageError(f"spec.json names a class it may not: {data['type']!r}")
        known = {item.name for item in dataclasses.fields(cls) if item.init}
        unknown = set(data["fields"]) - known
        if unknown:
            raise PackageError(f"spec.json gives {cls.__name__} fields it does not have: {sorted(unknown)}")
        try:
            return cls(**{name: decode(item, classes) for name, item in data["fields"].items()})
        except (TypeError, ValueError) as error:
            raise PackageError(f"spec.json holds a {cls.__name__} that cannot be made: {error}") from None
    raise PackageError(f"spec.json holds an object of an unknown shape: keys {sorted(data)}")


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def check_member_name(name: Any, what: str, reserved: set[str]) -> str:
    """A path inside a package: relative, forward slashes, nothing that climbs out."""
    if not isinstance(name, str) or not name:
        raise PackageError(f"{what}: a path inside the package must be text")
    pure = PurePosixPath(name)
    if (
        "\\" in name
        or ":" in name
        or pure.is_absolute()
        or any(part in ("", ".", "..") for part in name.split("/"))
        or name in reserved
    ):
        raise PackageError(f"{what}: {name!r} is not a path inside the package")
    return name


def expect(value: Any, cls: type, what: str) -> Any:
    if not isinstance(value, cls):
        raise PackageError(f"spec.json: {what} is not a {cls.__name__}")
    return value


# --- writing ----------------------------------------------------------------


def replace_with(target: Path, members: dict[str, Path | bytes], *, as_zip: bool, overwrite: bool) -> None:
    """Write `members` to a sibling of `target`, then put it in `target`'s place."""
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
    try:
        if as_zip:
            staged = staging / target.name
            write_zip(staged, members)
        else:
            staged = staging / "package"
            for name, data in members.items():
                destination = staged / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(data, bytes):
                    destination.write_bytes(data)
                else:
                    shutil.copyfile(data, destination)
        if target.exists() or target.is_symlink():
            if not overwrite:
                raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:
                target.unlink()
        os.replace(staged, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def write_zip(path: Path, members: dict[str, Path | bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name in sorted(members):
            data = members[name]
            info = zipfile.ZipInfo(name, date_time=_ZIP_TIME)
            info.external_attr = 0o644 << 16
            # HDF5 is dense already: compressing it again costs time and saves nothing.
            info.compress_type = zipfile.ZIP_STORED if name.endswith((".h5", ".hdf5")) else zipfile.ZIP_DEFLATED
            if isinstance(data, bytes):
                archive.writestr(info, data)
            else:
                info.file_size = data.stat().st_size
                with open(data, "rb") as source, archive.open(info, "w", force_zip64=True) as sink:
                    shutil.copyfileobj(source, sink, _CHUNK_BYTES)


@dataclass
class PackedData:
    """A package's datasets, ready to write: the files it holds, the local
    files it names, and the datasets' definitions with their data taken out."""

    members: dict[str, Path | bytes]
    files: list[dict[str, Any]]
    local_files: list[dict[str, Any]]
    datasets: list[Dataset]
    hdf_datasets: list[HdfDataset]


def pack_data(
    datasets: Sequence[Dataset],
    hdf_datasets: Sequence[HdfDataset],
    *,
    keep_local: bool,
    package_folder: Path,
    reserved: set[str],
) -> PackedData:
    """Hold each dataset's data (or, with `keep_local`, name its local file)."""
    packed = PackedData(members={}, files=[], local_files=[], datasets=[], hdf_datasets=[])

    def hold(name: str, data: Path | bytes, what: str) -> None:
        check_member_name(name, what, reserved)
        if name in packed.members:
            raise PackageError(f"{what}: two data files are both at {name!r}")
        packed.members[name] = data
        if isinstance(data, bytes):
            digest, size = hashlib.sha256(data).hexdigest(), len(data)
        else:
            digest, size = file_sha256(data), data.stat().st_size
        packed.files.append({"path": name, "sha256": digest, "sizeBytes": size})

    for dataset in datasets:
        hold(dataset.path, dataset.csv_bytes(), f"dataset {dataset.id!r}")
        schema_only = {name: dataclasses.replace(spec, values=[]) for name, spec in dataset.arrays.items()}
        packed.datasets.append(dataclasses.replace(dataset, arrays=schema_only, csv_data=None))

    for source in hdf_datasets:
        stripped = dataclasses.replace(source, hdf5_source_path=None, local_path=None, local_path_relative=False)
        if source.local_path is not None:
            source.check_local_file_unchanged()
            if keep_local:
                packed.local_files.append(
                    {
                        "source": source.id,
                        "path": manifest_path(
                            source.local_path, given_relative=source.local_path_relative, package_folder=package_folder
                        ),
                        "sha256": source.sha256,
                        "sizeBytes": source.size_bytes,
                    }
                )
            else:
                # Copied in, it is held like any bundled file.
                hold(source.path, source.local_path, f"hdf dataset {source.id!r}")
                stripped = dataclasses.replace(stripped, sha256=None, size_bytes=None)
        elif source.url is None:
            assert source.hdf5_source_path is not None
            hold(source.path, Path(source.hdf5_source_path), f"hdf dataset {source.id!r}")
        packed.hdf_datasets.append(stripped)
    packed.files.sort(key=lambda entry: entry["path"])
    packed.local_files.sort(key=lambda entry: entry["source"])
    return packed


# --- reading ----------------------------------------------------------------


class Container:
    """The members of a package, folder or zip, each checked as it is taken."""

    def __init__(self, path: Path, what: str) -> None:
        self.path = path
        if path.is_dir():
            self.root: Path | None = Path(os.path.realpath(path))
            self.archive: zipfile.ZipFile | None = None
        elif zipfile.is_zipfile(path):
            self.root = None
            self.archive = zipfile.ZipFile(path)
        else:
            raise PackageError(f"{path}: not a {what} (neither a folder nor a zip)")

    def close(self) -> None:
        if self.archive is not None:
            self.archive.close()

    def _folder_member(self, name: str) -> Path:
        assert self.root is not None
        candidate = Path(os.path.realpath(self.root / name))
        if os.path.commonpath([candidate, self.root]) != str(self.root):
            raise PackageError(f"{self.path}: {name!r} leads out of the package")
        require_regular_file(candidate, f"{self.path}: {name}")
        return candidate

    def read(self, name: str) -> bytes:
        try:
            if self.archive is not None:
                return self.archive.read(name)
            return self._folder_member(name).read_bytes()
        except (KeyError, LocalFileError):
            raise PackageError(f"{self.path}: there is no {name} in the package") from None

    def verified_bytes(self, entry: dict[str, Any]) -> bytes:
        data = self.read(entry["path"])
        if len(data) != entry["sizeBytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise PackageError(f"{self.path}: {entry['path']} is not the file the manifest gives")
        return data

    def verified_file(self, entry: dict[str, Any]) -> Path:
        """A held file as a path on disk: the folder's own file, or one taken out of the zip."""
        name = entry["path"]
        if self.archive is None:
            try:
                path = self._folder_member(name)
            except LocalFileError:
                raise PackageError(f"{self.path}: there is no {name} in the package") from None
            if path.stat().st_size != entry["sizeBytes"] or file_sha256(path) != entry["sha256"]:
                raise PackageError(f"{self.path}: {name} is not the file the manifest gives")
            return path
        return _extracted(self.archive, self.path, entry)


def _extracted(archive: zipfile.ZipFile, package_path: Path, entry: dict[str, Any]) -> Path:
    """A zip member in the cache, named by its digest, so it is taken out (and checked) once."""
    from .cachedir import resolve_cache_dir

    folder = resolve_cache_dir() / "package-data"
    target = folder / f"{entry['sha256']}{PurePosixPath(entry['path']).suffix}"
    if target.is_file() and target.stat().st_size == entry["sizeBytes"]:
        return target
    folder.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=folder, prefix=".", suffix=".part")
    digest = hashlib.sha256()
    try:
        with os.fdopen(handle, "wb") as sink, archive.open(entry["path"]) as source:
            for chunk in iter(lambda: source.read(_CHUNK_BYTES), b""):
                digest.update(chunk)
                sink.write(chunk)
        if digest.hexdigest() != entry["sha256"] or os.path.getsize(name) != entry["sizeBytes"]:
            raise PackageError(f"{package_path}: {entry['path']} is not the file the manifest gives")
        os.replace(name, target)
    except KeyError:
        raise PackageError(f"{package_path}: there is no {entry['path']} in the package") from None
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return target


def load_json(container: Container, name: str) -> Any:
    try:
        return json.loads(container.read(name).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PackageError(f"{container.path}: {name} is not JSON: {error}") from None


def file_entries(manifest: dict[str, Any], key: str, path: Path) -> list[dict[str, Any]]:
    entries = manifest.get(key, [])
    if not isinstance(entries, list):
        raise PackageError(f"{path}: manifest {key} is not a list")
    checked = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise PackageError(f"{path}: manifest {key} holds something other than a file entry")
        if not is_sha256(entry.get("sha256")):
            raise PackageError(f"{path}: manifest {key} gives a sha256 that is not one")
        size = entry.get("sizeBytes")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise PackageError(f"{path}: manifest {key} gives a size that is not one")
        if not isinstance(entry.get("path"), str) or not entry["path"]:
            raise PackageError(f"{path}: manifest {key} gives an entry with no path")
        checked.append(entry)
    return checked


def is_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def held_entries(files: list[dict[str, Any]], package_path: Path, reserved: set[str]) -> dict[str, dict[str, Any]]:
    """The manifest's held files by path, each path checked and listed once."""
    by_path: dict[str, dict[str, Any]] = {}
    for entry in files:
        check_member_name(entry["path"], str(package_path), reserved)
        if entry["path"] in by_path:
            raise PackageError(f"{package_path}: the manifest lists {entry['path']!r} twice")
        by_path[entry["path"]] = entry
    return by_path


def unpack_data(
    container: Container,
    package_path: Path,
    *,
    datasets: Sequence[Dataset],
    hdf_datasets: Sequence[HdfDataset],
    files_by_path: dict[str, dict[str, Any]],
    local_entries: list[dict[str, Any]],
    local_suffix: str,
    reserved: set[str],
) -> tuple[list[Dataset], list[HdfDataset]]:
    """The datasets a package defines, each joined to its data: every held
    file checked, every local file under the local-path rules."""
    ids = [item.id for item in [*datasets, *hdf_datasets]]
    if len(ids) != len(set(ids)):
        raise PackageError(f"{package_path}: two datasets share an id")
    used: set[str] = set()

    def held(dataset_path: str, what: str) -> dict[str, Any]:
        check_member_name(dataset_path, what, reserved)
        entry = files_by_path.get(dataset_path)
        if entry is None:
            raise PackageError(f"{package_path}: {what}'s file {dataset_path!r} is not in the manifest")
        if dataset_path in used:
            raise PackageError(f"{package_path}: two datasets are both at {dataset_path!r}")
        used.add(dataset_path)
        return entry

    loaded_datasets = []
    for dataset in datasets:
        if not isinstance(dataset.path, str) or dataset.csv_data is not None:
            raise PackageError(f"{package_path}: dataset {dataset.id!r} is not one a package holds")
        if any(spec.values for spec in dataset.arrays.values()):
            raise PackageError(f"{package_path}: dataset {dataset.id!r} has values in its spec, not in its file")
        entry = held(dataset.path, f"dataset {dataset.id!r}")
        loaded_datasets.append(dataclasses.replace(dataset, csv_data=container.verified_bytes(entry)))

    may_name_local = container.archive is None and package_path.name.endswith(local_suffix)
    local_by_source = {}
    for entry in local_entries:
        if not may_name_local:
            raise PackageError(
                f"{package_path} names a file on this computer ({entry['path']}), but it is not a "
                f"*{local_suffix} folder; only a .local package may refer to local files, so it is corrupt"
            )
        local_by_source[entry.get("source")] = entry
    package_folder = Path(os.path.abspath(package_path)).parent

    loaded_hdf = []
    for source in hdf_datasets:
        what = f"hdf dataset {source.id!r}"
        if source.hdf5_source_path is not None or source.local_path is not None or source.local_path_relative:
            raise PackageError(f"{package_path}: {what} names a file by a path of its own")
        local = local_by_source.pop(source.id, None)
        if local is not None:
            if source.url is not None:
                raise PackageError(f"{package_path}: {what} is both remote and local")
            if is_network_path(local["path"]):
                raise LocalFileError(f"{what}: local path {local['path']!r} is a network path or URL; it was not opened")
            found = checked_local_file(
                LocalFile(path=local["path"], sha256=local["sha256"], size_bytes=local["sizeBytes"]),
                package_folder,
                f"{package_path}: {what}",
            )
            absolute = Path(os.path.abspath(found))
            loaded_hdf.append(
                dataclasses.replace(
                    source,
                    hdf5_source_path=absolute,
                    local_path=absolute,
                    local_path_relative=not Path(local["path"]).is_absolute(),
                    sha256=local["sha256"],
                    size_bytes=local["sizeBytes"],
                )
            )
        elif source.url is not None:
            if source.sha256 is None or source.size_bytes is None:
                raise PackageError(f"{package_path}: remote {what} has no sha256 or size")
            loaded_hdf.append(source)
        else:
            entry = held(source.path, what)
            loaded_hdf.append(
                dataclasses.replace(source, hdf5_source_path=container.verified_file(entry), sha256=None, size_bytes=None)
            )
    if local_by_source:
        raise PackageError(f"{package_path}: local files are named for sources it does not have")
    return loaded_datasets, loaded_hdf


# --- Dhall ------------------------------------------------------------------


def check_no_imports(text: str, what: str) -> None:
    """Refuse Dhall that imports anything: a package's fragments are spliced into a project."""
    from .dhall_subset import DhallError, _Tokenizer

    try:
        tokens = _Tokenizer(text, what).tokens()
    except DhallError as error:
        raise PackageError(f"{what} is not Dhall Limelight writes: {error}") from None
    imports = [token.text for token in tokens if token.kind == "import"]
    if imports:
        raise PackageError(f"{what} imports {imports[0]!r}; a package may not import anything")


def dataset_fragments(datasets: Sequence[Dataset], hdf_datasets: Sequence[HdfDataset]) -> Iterator[tuple[str, str]]:
    """Everything of these datasets that becomes Dhall in the project, as the project will render it."""
    for dataset in datasets:
        yield dataset.render_source(), f"dataset {dataset.id!r}"
    for source in hdf_datasets:
        # Its index is the one fragment not quoted; the rest is rendered from checked values.
        yield source.index.expr, f"hdf dataset {source.id!r}'s index"
        for spec in source.y_arrays:
            yield spec.render(), f"hdf dataset {source.id!r}'s array {spec.name!r}"
        for code in source.status_codes:
            yield code.render(), f"hdf dataset {source.id!r}'s status code {code.code!r}"
