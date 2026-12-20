"""What packages share: writing the same bytes every time, and taking a
target's place only once written whole.

A project bundle (`bundle.py`) and a project written as a zip use these.
Figure packages are figo's, which writes its own (`figo.write`, `figo.mpl.write`).
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import shutil
import zipfile
from pathlib import Path
from typing import Iterator

from .errors import LimelightError

# A fixed time for every zip entry, so the same package zips to the same bytes.
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
_CHUNK_BYTES = 1 << 20


class PackageError(LimelightError):
    """A package cannot be written, or is not one that can be read."""


# --- writing ----------------------------------------------------------------


def sha256_of_file(path: Path) -> str:
    """The SHA-256 of the file at `path`, as lower-case hex."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@contextlib.contextmanager
def replacing(target: Path, *, folder: bool, overwrite: bool = True) -> Iterator[Path]:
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
