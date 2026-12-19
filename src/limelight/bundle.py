"""`LL bundle`: turn a `.llf` package folder into its self-contained
`.limelight` zip (or another `.llf` folder).

A folder's datasets may name files outside it (a build's working folder).
Each dataset is bundled again from where its files are, by `ss.bundle`
(`datasets.save_dataset`): every file copied in beside its `.ssrec`, only up
to the extent the spec checks (a file still growing is copied as the spec
knew it), and verified against the checks before it is named. Its identity
and signatures are over its values, which are the same. A `url` file stays a
url: it is already portable. The result reads as a zip does: every dataset
confined to the package.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .package_io import replace_with
from .datasets import load_spec, save_dataset
from .errors import LimelightError
from .reader import FOLDER_SUFFIXES, ZIP_SUFFIXES, open_limelight


def default_output(package_path: Path) -> Path:
    """`name.llf` bundles to `name.limelight` beside it."""
    folder_suffix = next(suffix for suffix in FOLDER_SUFFIXES if package_path.name.endswith(suffix))
    return package_path.with_name(package_path.name[: -len(folder_suffix)] + ZIP_SUFFIXES[0])


def bundle(package_path: str | Path, output: str | Path | None = None, *, overwrite: bool = False) -> Path:
    """Bundle the `.llf` package folder at `package_path`; return where the result is.

    Unlike the writers, which replace what their build step made, this
    refuses an existing `output` unless `overwrite`: what it writes is a
    reader's copy, made by hand (`LL bundle --overwrite`), and the default
    name is beside the folder, where a file of that name may be anyone's."""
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

    root = source_path.resolve()
    with open_limelight(source_path) as package:
        manifest = package.manifest()
    # Read where they are, so their relative paths name what they did.
    specs = {relative: load_spec(root / relative, confine="checked", what=f"dataset {relative}")
             for relative in manifest.datasets}
    data = {root / relative for relative in specs} | {Path(path) for spec in specs.values() for path in spec.files()}
    with TemporaryDirectory(prefix="limelight-bundle-") as tmp:
        staged = Path(tmp) / "package"
        for item in sorted(root.rglob("*")):
            if item.is_file() and item not in data:
                (staged / item.relative_to(root)).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, staged / item.relative_to(root))
        for relative, spec in specs.items():
            path = staged / relative
            save_dataset(spec, path.parent, path.name.removesuffix(".ssrec"), bundle=True)
        with open_limelight(staged, confine=True) as package:  # as a zip's datasets are
            package.checked()

        members: dict[str, Path | bytes] = {
            item.relative_to(staged).as_posix(): item for item in staged.rglob("*") if item.is_file()
        }
        replace_with(target, members, as_zip=as_zip, overwrite=overwrite)
    return target
