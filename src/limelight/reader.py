from __future__ import annotations

import shutil
import zipfile
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any

from . import dhall_subset


class LimelightError(RuntimeError):
    """Raised when a Limelight package cannot be opened or interpreted."""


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


# What a package made by an older Limelight is told.
REBUILD = "it was made by an older Limelight (its datasets are not seriessource recordings); rebuild it with this one"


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
                root = _find_package_root(extraction_root)
            except Exception:
                temporary_directory.cleanup()
                raise

            return cls(
                path=package_path.resolve(),
                root=root,
                temporary_directory=temporary_directory,
                confine=True,
            )

        raise FileNotFoundError(package_path)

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

    def manifest_text(self) -> str:
        return self.read_text("project.dhall")

    def manifest_json(self) -> dict[str, Any]:
        """Evaluate project.dhall to the JSON-shaped dict the rest of the app reads.

        The built-in evaluator reads every manifest the writer produces; a
        hand-written one beyond that subset is refused.
        """

        manifest_path = self.package_path("project.dhall")
        try:
            manifest = dhall_subset.load(manifest_path)
        except dhall_subset.DhallError as error:
            raise LimelightError(str(error)) from error
        if not isinstance(manifest, dict):
            raise LimelightError(f"{manifest_path} does not evaluate to a record")
        return manifest

    def datasets(self) -> dict[str, Any]:
        """Its datasets, seriessource `RecordingSpec`s by id, loaded (once)
        from the `.ssrec`s the manifest names: confined (`confine`), every
        array checked. A spec that cannot be made, or two with one id, make
        the package invalid (`LimelightError`)."""
        if self._datasets is None:
            self._datasets = self._load_datasets(self.manifest_json())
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
            self._figures = self._load_figures(self.manifest_json())
        return self._figures

    def _load_figures(self, manifest: dict[str, Any]) -> dict[str, Any]:
        import pfig

        found: dict[str, Any] = {}
        for relative in manifest["figures"]:
            if not isinstance(relative, str):
                raise LimelightError(f"{self.path}: its figures are not figure documents: it was made by an older "
                                     "Limelight; rebuild it with this one")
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

    def checked(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Its manifest and datasets, the package checked whole
        (`validate_manifest_semantics`): what every reader of a package opens
        it for. A package that is not valid raises LimelightError."""
        from .semantic import validate_manifest_semantics

        manifest = self.manifest_json()
        if self._datasets is None:
            self._datasets = self._load_datasets(manifest)
        validate_manifest_semantics(manifest, self._datasets, self.figures())
        return manifest, self._datasets

    def _load_datasets(self, manifest: dict[str, Any]) -> dict[str, Any]:
        from .datasets import load_spec

        _require_current(manifest, self.path)
        found: dict[str, Any] = {}
        for relative in manifest["datasets"]:
            spec = load_spec(self.package_path(relative), confine=self.confine, what=f"dataset {relative}")
            if spec.id in found:
                raise LimelightError(f"two datasets are called {spec.id!r}: {relative} and another")
            found[spec.id] = spec
        return found


def _require_current(manifest: dict[str, Any], path: Path) -> None:
    """Refuses a manifest of the old language, whose datasets were `sources`."""
    if "sources" in manifest or not isinstance(manifest.get("datasets"), list):
        raise LimelightError(f"{path}: {REBUILD}")


def _require_manifest(root: Path) -> None:
    if not (root / "project.dhall").is_file():
        raise LimelightError(f"{root} does not contain project.dhall")


def _find_package_root(extraction_root: Path) -> Path:
    if (extraction_root / "project.dhall").is_file():
        return extraction_root

    candidates = [item.parent for item in extraction_root.rglob("project.dhall")]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise LimelightError("Limelight archive does not contain project.dhall")
    raise LimelightError("Limelight archive contains multiple project.dhall files")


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
