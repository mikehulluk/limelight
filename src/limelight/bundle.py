"""`LL bundle`: turn a package folder into a self-contained package - for a
`.llf.local`, its self-contained twin; for a `.llf`, its `.limelight` zip.

Every local file the package names is checked by the same rules as reading
it (local_files.verified_path: regular file, not on the network, the size and
SHA-256 the manifest records) and copied into the package at the source's
`path`; the manifest's `local` entry becomes `None`. Nothing else changes:
fingerprints and signatures are over the file's digest, which is the same.
Remote sources stay remote; a URL is already portable.

The result is a `.llf` folder, or a `.limelight`/`.ll` zip, and nothing in it
refers to this computer any more. A `.llf` folder has no local files, so
bundling it only checks it and zips it.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from .local_files import LocalFileError, is_local_package_name, local_file_of, verified_path
from .reader import FOLDER_SUFFIXES, LOCAL_FOLDER_SUFFIX, ZIP_SUFFIXES, LimelightError, open_limelight
from .semantic import validate_manifest_semantics

_LOCAL_SOME = re.compile(r"\blocal\s*=\s*Some\b")
_LOCAL_NONE = "local = None Limelight.LocalFile"


def default_output(package_path: Path) -> Path:
    """`name.llf.local` bundles to `name.llf` beside it, and `name.llf` to `name.limelight`."""
    if is_local_package_name(package_path):
        return package_path.with_name(package_path.name[: -len(".local")])
    folder_suffix = next(suffix for suffix in FOLDER_SUFFIXES if package_path.name.endswith(suffix))
    return package_path.with_name(package_path.name[: -len(folder_suffix)] + ZIP_SUFFIXES[0])


def bundle(package_path: str | Path, output: str | Path | None = None, *, overwrite: bool = False) -> Path:
    """Bundle the package folder at `package_path` - a `.llf.local` or `.llf` (or a
    dataset package's `.lldsf.local` or `.lldsf`); return where the result is."""
    source_path = Path(package_path)
    if source_path.name.endswith((".lldsf.local", ".lldsf")):
        from .dataset_package import bundle_dataset_package

        return bundle_dataset_package(source_path, output, overwrite=overwrite)
    is_folder = is_local_package_name(source_path) or source_path.name.endswith(FOLDER_SUFFIXES)
    if not is_folder or not source_path.is_dir():
        raise LimelightError(
            f"{source_path}: only a *{LOCAL_FOLDER_SUFFIX} or {', '.join('*' + s for s in FOLDER_SUFFIXES)} folder can be bundled"
        )
    target = Path(output) if output is not None else default_output(source_path)
    if target.resolve() == source_path.resolve():
        raise LimelightError(f"{target}: a package cannot be bundled onto itself")
    as_zip = target.name.endswith(ZIP_SUFFIXES)
    if not as_zip and not target.name.endswith(FOLDER_SUFFIXES):
        raise LimelightError(
            f"{target}: a bundled package is a {', '.join(FOLDER_SUFFIXES)} folder or a "
            f"{' or '.join(ZIP_SUFFIXES)} zip"
        )
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} already exists")

    with open_limelight(source_path) as package, TemporaryDirectory(prefix="limelight-bundle-") as tmp:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest)
        staged = Path(tmp) / "package"
        shutil.copytree(package.root, staged)

        local_sources = [source for source in manifest["sources"] if local_file_of(source) is not None]
        for source in local_sources:
            file_path = verified_path(package, source)
            destination = _inside(staged, source["path"], source["id"])
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file_path, destination)
            # The copy is what the bundle holds, so it is what must match.
            if destination.stat().st_size != local_file_of(source).size_bytes:  # type: ignore[union-attr]
                raise LocalFileError(f"Source {source['id']!r}: {file_path} changed while it was being copied")

        manifest_file = staged / "project.dhall"
        manifest_file.write_text(
            _drop_local_entries(manifest_file.read_text(encoding="utf-8"), len(local_sources)), encoding="utf-8"
        )
        _check_bundled(staged)

        if target.exists():
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        if as_zip:
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for item in sorted(staged.rglob("*")):
                    if item.is_file():
                        archive.write(item, item.relative_to(staged))
        else:
            shutil.copytree(staged, target)
    return target


def _inside(root: Path, relative: str, source_id: str) -> Path:
    target = (root / relative).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        raise LimelightError(f"Source {source_id!r}: path {relative!r} escapes the package") from None
    return target


def _drop_local_entries(text: str, expected: int) -> str:
    """project.dhall with every `local = Some {...}` made `local = None ...`.

    The braces are matched outside string literals. The count must be the
    number of local sources the manifest evaluated to, so a hand-written
    manifest spelled some other way is refused rather than half-rewritten.
    """
    pieces: list[str] = []
    position = 0
    replaced = 0
    for match in _LOCAL_SOME.finditer(text):
        if match.start() < position:
            continue
        open_brace = text.find("{", match.end())
        if open_brace < 0 or text[match.end() : open_brace].strip():
            break
        close_brace = _matching_brace(text, open_brace)
        pieces.append(text[position : match.start()])
        pieces.append(_LOCAL_NONE)
        position = close_brace + 1
        replaced += 1
    pieces.append(text[position:])
    if replaced != expected:
        raise LimelightError(
            f"project.dhall names {expected} local file(s) but {replaced} could be rewritten; "
            "bundle can only rewrite a manifest written by Limelight"
        )
    return "".join(pieces)


def _matching_brace(text: str, open_brace: int) -> int:
    depth = 0
    index = open_brace
    while index < len(text):
        char = text[index]
        if char == '"':
            index += 1
            while index < len(text) and text[index] != '"':
                index += 2 if text[index] == "\\" else 1
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise LimelightError("project.dhall has an unclosed record")


def _check_bundled(staged: Path) -> None:
    """The staged package reads, and names no local file."""
    with open_limelight(staged) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest)
        leftover = [source["id"] for source in manifest["sources"] if local_file_of(source) is not None]
    if leftover:
        raise LimelightError(f"bundling left local files in sources {', '.join(map(repr, leftover))}")
