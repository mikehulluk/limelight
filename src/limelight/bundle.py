"""`LL bundle`: turn a `.llf` package folder into its self-contained
`.limelight` zip (or another `.llf` folder).

A folder's datasets may name files outside it (a build's working folder);
every such file is copied in beside its `.ssrec`, only up to the extent the
spec checks (a file still growing is copied as the spec knew it), and the
spec saved again naming the copy. Its identity and signatures are over its
values, which are the same. A `url` file stays a url: it is already portable.
The result reads as a zip does: every dataset confined to the package.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

import seriessource as ss

from .datasets import _extent_end, files_of, load_spec, place, with_files
from .reader import FOLDER_SUFFIXES, ZIP_SUFFIXES, LimelightError, open_limelight
from .semantic import validate_manifest_semantics, verify_datasets


def default_output(package_path: Path) -> Path:
    """`name.llf` bundles to `name.limelight` beside it."""
    folder_suffix = next(suffix for suffix in FOLDER_SUFFIXES if package_path.name.endswith(suffix))
    return package_path.with_name(package_path.name[: -len(folder_suffix)] + ZIP_SUFFIXES[0])


def bundle(package_path: str | Path, output: str | Path | None = None, *, overwrite: bool = False) -> Path:
    """Bundle the `.llf` package folder at `package_path`; return where the result is."""
    source_path = Path(package_path)
    if not source_path.name.endswith(FOLDER_SUFFIXES) or not source_path.is_dir():
        raise LimelightError(f"{source_path}: only a {', '.join('*' + s for s in FOLDER_SUFFIXES)} folder can be bundled")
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

    with TemporaryDirectory(prefix="limelight-bundle-") as tmp:
        staged = Path(tmp) / "package"
        shutil.copytree(source_path, staged)
        root = source_path.resolve()
        with open_limelight(source_path) as package:
            manifest = package.manifest_json()
        for relative in manifest["datasets"]:
            # Read where it is, so its relative paths name what they did;
            # its files inside the package are the staged copies.
            spec = load_spec(root / relative, confine="checked", what=f"dataset {relative}")
            inside = {
                file.path: str(staged / Path(file.path).relative_to(root))
                for file in files_of(spec)
                if isinstance(file, ss.Path) and Path(file.path).is_relative_to(root)
            }
            for original, copy in inside.items():
                # A file still growing is bundled as the spec knew it.
                end = _extent_end(spec, original)
                if end is not None:
                    with open(copy, "r+b") as handle:
                        handle.truncate(end)
            spec = with_files(spec, inside) if inside else spec
            path = staged / relative
            place(spec, path.parent, path.name.removesuffix(".ssrec"), bundle=True, within=staged).save(path)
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


def _check_bundled(staged: Path) -> None:
    """The staged package reads as a zip does (every dataset inside it), and
    every file it holds is the one its dataset checks."""
    with open_limelight(staged) as package:
        package.is_archive = True  # confined as a zip's datasets are
        manifest = package.manifest_json()
        datasets = package.datasets(manifest)
        validate_manifest_semantics(manifest, datasets)
        # Every copy is read back against its checks, so a file that changed
        # since the spec was made is refused here, not by whoever opens it.
        verify_datasets(datasets)
