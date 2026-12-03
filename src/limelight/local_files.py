"""HDF5 files a `.llf.local` package names by path on this computer.

A local source is the third residency of an hdf source, beside bundled (the
file is in the package) and remote (it is at a URL): the manifest gives the
file's path, its SHA-256 and its size, and the file is read where it is. It
is what lets a long report be built and proofed over and over without
copying its large data into the package each time; `LL bundle` copies the
data in once, when the package is about to leave the machine.

A package may come from someone else, so a local reference is untrusted
input, and these rules hold wherever one is read (see
doc/design/incremental-building.md, "Local-path rules"):

- only a package opened as a `*.llf.local` folder - by the name it was
  opened under, before any symlink is followed - may refer to local files;
  anywhere else such an entry makes the package corrupt;
- no network paths: a UNC path or a URL is refused before anything is
  opened, since on Windows merely opening a UNC path sends the user's
  credentials to its host;
- only regular files: no directories, FIFOs, sockets or devices;
- the size and the full SHA-256 are always checked before the file is used,
  and a mismatch is an error. This is what stops a hostile manifest reading
  out a private file: it cannot name the digest of a file it has not seen.

A relative path is relative to the folder that holds the package, so a
package and its data can move together; `..` is allowed. Digests are cached
by (path, size, mtime) in the user's cache folder, never in a package, so an
unchanged multi-GB file is not hashed again on every build or open. The
known cost: a file changed without its size or mtime changing keeps its old
digest, the trade-off make and Snakemake make too.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any

from .reader import LimelightError

LOCAL_PACKAGE_SUFFIXES: tuple[str, ...] = (".llf.local",)
_SHA256 = re.compile(r"[0-9a-f]{64}")
# A URL scheme is at least two characters, so `C:\data` (a drive) is not one.
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:")
_CHUNK_BYTES = 1 << 20


class LocalFileError(LimelightError):
    """A local file is not allowed here, is missing, or is not what the manifest says."""


@dataclass(frozen=True)
class LocalFile:
    path: str
    sha256: str
    size_bytes: int


def local_file_of(source: dict[str, Any]) -> LocalFile | None:
    """The local file an hdf source names, or None for a bundled or remote one."""
    local = source.get("local")
    if not local:
        return None
    return LocalFile(path=local["path"], sha256=local["sha256"], size_bytes=int(local["sizeBytes"]))


def is_local_package_name(path: str | os.PathLike[str]) -> bool:
    """Whether a package's name, as given, makes it a `.local` package."""
    name = PurePath(path).name
    return any(name.endswith(suffix) for suffix in LOCAL_PACKAGE_SUFFIXES)


def is_network_path(text: str) -> bool:
    """A UNC path (in any spelling: `\\\\host`, `//host`, `\\\\?\\UNC\\...`) or a URL.

    Any path that starts with two separators is refused, whichever way they
    lean: on Windows they all reach the network or a device namespace.
    """
    text = text.strip()
    if len(text) >= 2 and text[0] in "/\\" and text[1] in "/\\":
        return True
    return _URL.match(text) is not None


def validate_local(local: dict[str, Any], context: str) -> None:
    """Raise LimelightError for a local file entry the app could not honour."""
    path = str(local["path"])
    if not path.strip():
        raise LimelightError(f"{context}: local path is empty")
    if is_network_path(path):
        raise LimelightError(f"{context}: local path {path!r} is a network path or URL; only paths on this computer are allowed")
    if not _SHA256.fullmatch(local["sha256"]):
        raise LimelightError(f"{context}: local sha256 must be 64 lower-case hexadecimal characters")
    if int(local["sizeBytes"]) <= 0:
        raise LimelightError(f"{context}: local sizeBytes must be more than zero")


def manifest_path(file_path: Path, *, given_relative: bool, package_folder: Path) -> str:
    """How a manifest written in `package_folder` names `file_path`.

    A path the writer was given as relative is stored relative to the folder
    holding the package (so the two can move together); an absolute one is
    stored as it is. A file on another drive than the package cannot be
    named relatively, and is stored absolute.
    """
    if given_relative:
        try:
            return Path(os.path.relpath(file_path, package_folder)).as_posix()
        except ValueError:
            pass
    return str(file_path)


def resolve_path(text: str, package_folder: Path) -> Path:
    """Where a manifest's local path points: relative to the folder holding the package."""
    path = Path(text)
    return path if path.is_absolute() else package_folder / path


def require_regular_file(path: Path, context: str) -> os.stat_result:
    """The file's stat, if it is a regular file; LocalFileError otherwise."""
    try:
        info = os.stat(path)
    except FileNotFoundError:
        raise LocalFileError(f"{context}: there is no file at {path}") from None
    except OSError as error:
        raise LocalFileError(f"{context}: cannot read {path}: {error.strerror or error}") from None
    if not stat.S_ISREG(info.st_mode):
        raise LocalFileError(f"{context}: {path} is not a regular file")
    return info


def file_sha256(path: Path, *, cache_dir: Path | None = None) -> str:
    """The file's SHA-256, from the digest cache if its path, size and mtime are unchanged."""
    before = os.stat(path)
    entry = _cache_entry(path, before, cache_dir)
    try:
        cached = entry.read_text(encoding="ascii").strip()
        if _SHA256.fullmatch(cached):
            return cached
    except OSError:
        pass

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_BYTES), b""):
            digest.update(chunk)
    result = digest.hexdigest()

    after = os.stat(path)
    if (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns):
        _write_cache_entry(entry, result)
    return result


def verified_path(package: Any, source: dict[str, Any]) -> Path:
    """The local file of `source`, once every local-path rule has passed.

    `package` is the open LimelightPackage: whether it may refer to local
    files at all, and where a relative path starts, both come from it.
    """
    local = local_file_of(source)
    assert local is not None
    context = f"Source {source['id']!r}"
    opened = Path(package.opened_path)
    if package.is_archive or not is_local_package_name(opened):
        raise LocalFileError(
            f"{context} names a file on this computer ({local.path}), but {opened.name} is not a "
            f"{' or '.join(LOCAL_PACKAGE_SUFFIXES)} folder; only a .local package may refer to local "
            "files, so this package is corrupt"
        )
    return checked_local_file(local, opened.parent, context)


def checked_local_file(local: LocalFile, package_folder: Path, context: str) -> Path:
    """Where `local` is, once the file rules have passed: not a network path, a
    regular file, and the size and SHA-256 recorded for it.

    The caller has already decided the package may refer to local files at
    all; `package_folder` is the folder holding it, which a relative path
    starts from.
    """
    if is_network_path(local.path):
        raise LocalFileError(f"{context}: local path {local.path!r} is a network path or URL; it was not opened")
    path = resolve_path(local.path, package_folder)
    info = require_regular_file(path, context)
    if info.st_size != local.size_bytes:
        raise LocalFileError(
            f"{context}: {path} is {info.st_size} bytes, not the {local.size_bytes} the package says; "
            "it has changed since the package was written"
        )
    if file_sha256(path) != local.sha256:
        raise LocalFileError(
            f"{context}: {path} does not have the SHA-256 the package gives for it; "
            "it has changed since the package was written"
        )
    return path


def _cache_root(cache_dir: Path | None) -> Path:
    if cache_dir is not None:
        return cache_dir
    from .cachedir import resolve_cache_dir

    return resolve_cache_dir() / "local-file-digests"


def _cache_entry(path: Path, info: os.stat_result, cache_dir: Path | None) -> Path:
    key = f"{os.path.realpath(path)}\0{info.st_size}\0{info.st_mtime_ns}"
    return _cache_root(cache_dir) / hashlib.sha256(key.encode("utf-8")).hexdigest()


def _write_cache_entry(entry: Path, digest: str) -> None:
    """Best effort: a cache that cannot be written only costs a re-hash next time."""
    try:
        entry.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=entry.parent, prefix=".", suffix=".part")
        with os.fdopen(handle, "w", encoding="ascii") as output:
            output.write(digest)
        os.replace(name, entry)
    except OSError:
        pass
