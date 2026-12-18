"""What packages share: the spec encoding of figure packages, member paths,
and writing the same bytes every time.

A package may come from somewhere else, so everything read here is checked:
member paths that stay inside the package, only the writer's own data
classes in a spec, and no Dhall fragment that imports anything, since a
package's fragments are spliced into the project's manifest. Its data are
seriessource recordings, whose values seriessource checks as they are read.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import secrets
import shutil
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

import numpy as np

from . import writer as _writer
from .reader import LimelightError
from .signing import DocumentSignature

MANIFEST = "manifest.json"
SPEC = "spec.json"
# A fixed time for every zip entry, so the same package zips to the same bytes.
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
_CHUNK_BYTES = 1 << 20


class PackageError(LimelightError):
    """A package cannot be written, or is not one that can be read."""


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


@contextlib.contextmanager
def replacing(target: Path, *, folder: bool, overwrite: bool) -> Iterator[Path]:
    """Where to write what takes `target`'s place: a new folder (`folder`)
    or the path of a new file, beside `target`, so a folder's relative paths
    name what they will from `target`. It takes `target`'s place only once
    written whole; whatever goes wrong leaves `target` as it was."""
    if (target.exists() or target.is_symlink()) and not overwrite:
        raise FileExistsError(f"{target} already exists; pass overwrite=True to replace it")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Made as mkdir makes a folder (its mode from the umask), not mkdtemp's 0700.
    staging = target.with_name(f".{target.name}.{secrets.token_hex(6)}")
    staging.mkdir()
    staged = staging if folder else staging / target.name
    try:
        yield staged
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
        os.replace(staged, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def replace_with(target: Path, members: dict[str, Path | bytes], *, as_zip: bool, overwrite: bool) -> None:
    """Write `members` as a zip or a folder that takes `target`'s place (`replacing`)."""
    with replacing(target, folder=not as_zip, overwrite=overwrite) as staged:
        if as_zip:
            write_zip(staged, members)
        else:
            write_members(staged, members)


def write_members(folder: Path, members: dict[str, Path | bytes]) -> None:
    for name, data in members.items():
        destination = folder / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            destination.write_bytes(data)
        else:
            shutil.copyfile(data, destination)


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


def is_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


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
