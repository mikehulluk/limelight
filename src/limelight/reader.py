from __future__ import annotations

import shutil
import zipfile
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .manifest import Manifest


class LimelightError(RuntimeError):
    """Raised when a Limelight package cannot be opened or interpreted."""


class PackageNotFoundError(LimelightError, FileNotFoundError):
    """There is nothing at the path a package was opened from."""

    reason = "no such file or folder"

    def __init__(self, path: str | Path) -> None:
        super().__init__(f"{path}: {self.reason}")


# The file extensions a package carries. `.limelight` is an archive, always
# fully bundled. `.llf` is the folder
# form, which may name data files outside it (a build's working folder);
# `LL bundle` makes it self-contained. The reader itself tells a folder from
# a zip by content, never by the name: a zip is extracted whole, and its
# datasets may name only files inside it.
ZIP_SUFFIXES: tuple[str, ...] = (".limelight",)
FOLDER_SUFFIXES: tuple[str, ...] = (".llf",)
# Every name a package may have, for file dialogs.
PACKAGE_SUFFIXES: tuple[str, ...] = (*ZIP_SUFFIXES, *FOLDER_SUFFIXES)

# Where a project holds each figure's document (pfig's `spec.json`).
FIGURES_FOLDER = "figures"


def figure_document_path(figure_id: str) -> str:
    """The path in a package of figure `figure_id`'s document."""
    return f"{FIGURES_FOLDER}/{figure_id}.json"


# Where a package holds its manifest, and where a package made by an older
# Limelight held its own (refused: rebuild it).
MANIFEST_NAME = "project.json"
OLD_MANIFEST_NAME = "project.dhall"

# What a package made by an older Limelight is told.
REBUILD = "it was made by an older Limelight; rebuild it with this one"


def open_limelight(path: str | Path, *, confine: bool | str | None = None) -> "LimelightPackage":
    """The package at `path`, a folder or a zip (see `LimelightPackage.confine`)."""
    return LimelightPackage.open(path, confine=confine)


class LimelightPackage:
    def __init__(
        self,
        *,
        path: Path,
        root: Path,
        temporary_directory: TemporaryDirectory[str] | None = None,
        confine: bool | str,
    ) -> None:
        self.path = path.resolve()
        self.root = root.resolve()
        # How its datasets are loaded (seriessource's `confine`): a zip's
        # name only files inside it; a folder's may name checked files
        # anywhere (a build's working folder), unless opened confined.
        self.confine = confine
        self._temporary_directory = temporary_directory
        self._manifest: Manifest | None = None
        self._datasets: dict[str, Any] | None = None
        self._figures: dict[str, Any] | None = None

    @classmethod
    def open(cls, path: str | Path, *, confine: bool | str | None = None) -> "LimelightPackage":
        package_path = Path(path)
        if package_path.is_dir():
            root = package_path.resolve()
            _require_manifest(root)
            return cls(path=root, root=root, confine="checked" if confine is None else confine)

        if package_path.is_file():
            if not zipfile.is_zipfile(package_path):
                raise LimelightError(f"{package_path} is not a Limelight folder or zip archive")

            temporary_directory = TemporaryDirectory(prefix="limelight-open-")
            extraction_root = Path(temporary_directory.name)
            try:
                extract_zip(package_path, extraction_root)
                root = _find_package_root(extraction_root, package_path)
            except Exception:
                temporary_directory.cleanup()
                raise

            return cls(
                path=package_path.resolve(),
                root=root,
                temporary_directory=temporary_directory,
                confine=True,
            )

        raise PackageNotFoundError(package_path)

    def close(self) -> None:
        if self._temporary_directory is not None:
            self._temporary_directory.cleanup()
            self._temporary_directory = None

    def __enter__(self) -> "LimelightPackage":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def __del__(self) -> None:
        self.close()

    def package_path(self, relative_path: str | Path) -> Path:
        root = self.root.resolve()
        target = (root / relative_path).resolve()
        try:
            target.relative_to(root)
        except ValueError as error:
            raise LimelightError(f"{relative_path} escapes the Limelight package root") from error
        return target

    def read_bytes(self, relative_path: str | Path) -> bytes:
        return self.package_path(relative_path).read_bytes()

    def read_text(self, relative_path: str | Path, *, encoding: str = "utf-8") -> str:
        return self.package_path(relative_path).read_text(encoding=encoding)

    def manifest_bytes(self) -> bytes:
        """The bytes of its `project.json`."""
        return self.read_bytes(MANIFEST_NAME)

    def manifest(self) -> "Manifest":
        """Its manifest, `project.json`, read (once) by `manifest.loads`,
        which checks every rule the manifest alone can break; one that
        breaks one makes the package invalid (`manifest.ManifestError`, a
        LimelightError naming the place)."""
        if self._manifest is None:
            from . import manifest

            self._manifest = manifest.loads(self.manifest_bytes())
        return self._manifest

    def datasets(self) -> dict[str, Any]:
        """Its datasets, seriessource `RecordingSpec`s by id, loaded (once)
        from the `.ssrec`s the manifest names: confined (`confine`), every
        array checked. A spec that cannot be made, or two with one id, make
        the package invalid (`LimelightError`)."""
        if self._datasets is None:
            self._datasets = self._load_datasets(self.manifest())
        return self._datasets

    def figures(self) -> dict[str, Any]:
        """Its figures, pfig's model (`pfig.FigurePackage`, a figure with its
        views and the parameters it uses) by id, in the order the manifest
        names them: each `figures/<id>.json`, a figure package's document
        (pfig's `spec.json`), read (once) by `pfig.loads`, which checks it
        against the format. A document that is not one, or not named after
        its figure, makes the package invalid (`LimelightError`). Checking
        them against the datasets is `checked`'s."""
        if self._figures is None:
            self._figures = self._load_figures(self.manifest())
        return self._figures

    def _load_figures(self, manifest: "Manifest") -> dict[str, Any]:
        import pfig

        found: dict[str, Any] = {}
        for relative in manifest.figures:
            try:
                package = pfig.loads(self.read_bytes(relative))
            except FileNotFoundError:
                raise LimelightError(f"figure {relative}: the package has no such file") from None
            except pfig.Error as error:
                raise LimelightError(f"figure {relative}: {error}") from None
            figure_id = package.figure.id
            if relative != figure_document_path(figure_id):
                raise LimelightError(f"figure {relative} is figure {figure_id!r}, which is "
                                     f"{figure_document_path(figure_id)}")
            if figure_id in found:
                raise LimelightError(f"two figures are called {figure_id!r}")
            found[figure_id] = package
        return found

    def checked(self) -> tuple["Manifest", dict[str, Any]]:
        """Its manifest and datasets, the package checked whole (its figures
        against its datasets, its story against both:
        `semantic.check_package`, which the writer runs too): what every
        reader of a package opens it for. A package that is not valid raises
        LimelightError."""
        from .semantic import check_package

        manifest = self.manifest()
        check_package(manifest, self.figures(), self.datasets(), self.story_markdown(manifest))
        return manifest, self.datasets()

    def story_markdown(self, manifest: "Manifest | None" = None) -> str:
        """Its story, the Markdown the manifest names. LimelightError if the
        package has no such file."""
        path = (manifest or self.manifest()).story.document_path
        try:
            return self.read_text(path)
        except FileNotFoundError:
            raise LimelightError(f"Story document {path!r}: the package has no such file") from None

    def _load_datasets(self, manifest: "Manifest") -> dict[str, Any]:
        from .datasets import load_spec

        found: dict[str, Any] = {}
        for relative in manifest.datasets:
            spec = load_spec(self.package_path(relative), confine=self.confine, what=f"dataset {relative}")
            if spec.id in found:
                raise LimelightError(f"two datasets are called {spec.id!r}: {relative} and another")
            found[spec.id] = spec
        return found


def _require_manifest(root: Path, where: Path | None = None) -> None:
    """A package holds `project.json`; one holding an older Limelight's
    manifest is refused, to be rebuilt."""
    if (root / MANIFEST_NAME).is_file():
        return
    if (root / OLD_MANIFEST_NAME).is_file():
        raise LimelightError(f"{where or root}: {REBUILD}")
    raise LimelightError(f"{where or root} does not contain {MANIFEST_NAME}")


def _find_package_root(extraction_root: Path, archive: Path) -> Path:
    if not (extraction_root / MANIFEST_NAME).is_file():
        candidates = [item.parent for item in extraction_root.rglob(MANIFEST_NAME)]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise LimelightError(f"{archive}: the archive holds {MANIFEST_NAME} more than once")
    _require_manifest(extraction_root, archive)
    return extraction_root


def extract_zip(archive_path: Path, destination: Path) -> None:
    """Extract a package's zip whole into `destination`, refusing a member
    whose path is not inside it."""
    destination = destination.resolve()
    with zipfile.ZipFile(archive_path) as archive:
        for info in archive.infolist():
            member = PurePosixPath(info.filename)
            target = (destination / Path(*member.parts)).resolve()
            if "\\" in info.filename or member.is_absolute() or ".." in member.parts or not target.is_relative_to(destination):
                raise LimelightError(f"{archive_path}: {info.filename!r} is not a path inside the package")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as handle:
                shutil.copyfileobj(source, handle)
