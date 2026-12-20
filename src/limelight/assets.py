"""What a project packages besides its figures and data: the story, with its images converted, numbered and signed
(`resolve_story`), and the fonts it carries (`bundled_font`)."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import pfig

from . import manifest
from .errors import LimelightError
from .images import (
    ConvertedImage,
    ImageConversionError,
    convert_image,
)
from .signing import DocumentSignature, sign_document
from .story_markdown import (
    ImageWidthError,
    numbered_story_items,
    resolve_cross_references,
    rewrite_image_destinations,
    story_image_references,
    unparsed_attribute_text,
)
from .typography import (
    REGULAR,
    is_variable_font,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BundledFontFace:
    """One static file of a font the package carries: one weight, upright or italic."""

    source_path: Path
    weight: int = REGULAR
    italic: bool = False


def _sign_all(content: bytes, signers: Sequence[tuple[str, bytes]]) -> list[DocumentSignature]:
    return [sign_document(content, signer=name, private_key_bytes=private_key) for name, private_key in signers]


def _is_remote_reference(source: str) -> bool:
    lowered = source.lower()
    return lowered.startswith(("http://", "https://", "data:", "//"))


def _first_set(*values: int | None) -> int:
    for value in values:
        if value is not None:
            return value
    raise ValueError("No value was set")


def _slugify_image_stem(stem: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return slug or "image"


def _image_id_from_source(source: str) -> str:
    """The default id for an image nobody declared explicitly.

    Derived from the reference as written so it is predictable enough to use as
    a cross-reference anchor without reaching for add_image().
    """

    return _slugify_image_stem(Path(source).stem)


@dataclass(frozen=True)
class DeclaredImage:
    """Settings `add_image` pinned for one source file.

    Declaring an image does not put it in the package by itself. The story
    document is the dependency list, and discovery walks it; this only says
    what to do when a particular source turns up.
    """

    id: str
    source_path: Path
    path: str | None
    max_width: int | None
    format: str | None
    quality: int | None
    display_width: "pfig.Millimetres | pfig.Percent | None"


@dataclass(frozen=True)
class ResolvedStory:
    """A story document as it will be packaged.

    Image references have been rewritten to their packaged paths, numbers have
    been assigned from story order, and the signatures cover the rewritten
    bytes rather than what the author wrote.
    """

    markdown: str
    assets: list["ImageAsset"]
    signatures: list[DocumentSignature]


@dataclass
class ImageAsset:
    """One image bundled into a package, with, from an SVG, the SVG to print.

    ``source_path`` is the file the author edited; ``path`` is where the
    converted copy lands in the package. The two are unrelated by design: an
    author organises a source tree for editing, and the project decides the
    package layout.
    """

    id: str
    source_path: Path
    path: str
    converted: ConvertedImage
    display_width: "pfig.Millimetres | pfig.Percent | None" = None

    @property
    def svg_path(self) -> str | None:
        if self.converted.svg_data is None:
            return None
        return Path(self.path).with_suffix(".svg").as_posix()

    def write_asset_file(self, package_root: Path) -> None:
        target = package_root / self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.converted.data)
        if self.converted.svg_data is not None:
            (package_root / self.svg_path).write_bytes(self.converted.svg_data)

    def entry(self) -> manifest.ImageAsset:
        """The image as the manifest declares it."""
        return manifest.ImageAsset(
            id=self.id,
            path=self.path,
            format=self.converted.format,
            display_width=self.display_width,
            svg_path=self.svg_path,
        )


@dataclass(frozen=True)
class StoryImages:
    """How a project packages its story's images: the settings `add_image`
    pinned (`declared`), the folder a relative path is resolved against
    (`base_dir`), the widest an image is kept (`max_width`), and the
    package folder they land in (`prefix`)."""

    declared: Sequence[DeclaredImage]
    base_dir: Path | None
    max_width: int
    prefix: str


def resolve_story(authored: str, images: "StoryImages", *, figures: Sequence[pfig.Figure],
                  views: Sequence[tuple[str, pfig.View]], signers: Sequence[tuple[str, bytes]]) -> ResolvedStory:
    """Package a story, `authored`: convert its images (`images`), rewrite
    their paths, number its `figures`' views (each `(figure id, view)` of
    `views`, and one named after a figure with none) and its images, resolve
    its cross-references, and sign it with `signers`."""
    assets, packaged_paths = package_story_images(authored, images)
    used_asset_paths: dict[str, str] = {}
    for asset in assets:
        for path in (asset.path, asset.svg_path):
            if path is None:
                continue
            existing_id = used_asset_paths.get(path)
            if existing_id is not None:
                raise LimelightError(f"ImageAsset {asset.id!r} and {existing_id!r} both use package path {path!r}")
            used_asset_paths[path] = asset.id
    markdown = rewrite_image_destinations(authored, packaged_paths.get)

    # Numbering runs on the packaged document, so it sees exactly what a
    # reader will, and images are keyed by the packaged path the rewrite
    # just produced.
    figure_view_numbers: dict[str, int] = {}
    image_numbers: dict[str, int] = {}
    # Tables are numbered in a count of their own.
    table_figure_ids = {figure.id for figure in figures if figure.table is not None}
    view_refs = {view.id: figure_id for figure_id, view in views}
    # A figure with no view of its own has one named after it.
    for figure in figures:
        if figure.id not in {figure_id for figure_id, _ in views}:
            view_refs.setdefault(figure.id, figure.id)
    for item in numbered_story_items(markdown, is_table=lambda view_id: view_refs.get(view_id) in table_figure_ids):
        if item.kind == "figureView":
            figure_view_numbers.setdefault(item.key, item.number)
        else:
            image_numbers.setdefault(item.key, item.number)

    # Cross-references are resolved into literal text here, so the packaged
    # prose carries "Figure 3" and the signed document says what it means.
    # A reader numbering the same document the same way gets the same 3.
    anchors = dict(figure_view_numbers)
    for asset in assets:
        if asset.path in image_numbers:
            anchors[asset.id] = image_numbers[asset.path]
    markdown = resolve_cross_references(markdown, anchors.get)

    signatures = (
        _sign_all(markdown.encode("utf-8"), signers) if signers else []
    )
    return ResolvedStory(
        markdown=markdown,
        assets=assets,
        signatures=signatures,
    )


def package_story_images(markdown: str, images: "StoryImages") -> tuple[list[ImageAsset], dict[str, str]]:
    """Convert every image the story references and place it in the package."""

    declared_by_source = {
        declared.source_path.resolve(): declared for declared in images.declared
    }
    used_sources: set[Path] = set()
    assets: list[ImageAsset] = []
    packaged_paths: dict[str, str] = {}
    used_ids: set[str] = set()

    stray = unparsed_attribute_text(markdown)
    if stray:
        raise ImageWidthError(
            f"Story has attribute text that did not attach to anything: {', '.join(stray)}. "
            'A percentage has to be quoted, as in {width="60%"}.'
        )

    for reference in story_image_references(markdown):
        source = reference.src
        if source in packaged_paths:
            continue
        if _is_remote_reference(source):
            raise ImageConversionError(
                f"Story image {source!r} is a remote reference. A package is self-contained and "
                "signed, so images have to be bundled rather than fetched."
            )

        if images.base_dir is None and not Path(source).is_absolute():
            raise ImageConversionError(
                f"Story image {source!r} is a relative path, and the story was set without a base_dir "
                "to resolve it against: set_story_markdown(..., base_dir=...), or set_story_markdown_file"
            )
        resolved_source = (Path(source) if images.base_dir is None else images.base_dir / source).resolve()
        declared = declared_by_source.get(resolved_source)
        if declared is not None:
            used_sources.add(resolved_source)

        converted = convert_image(
            resolved_source,
            max_width=_first_set(
                declared.max_width if declared is not None else None,
                images.max_width,
            ),
            format=declared.format if declared is not None else None,
            quality=declared.quality if declared is not None else None,
        )

        asset_id = declared.id if declared is not None else _image_id_from_source(source)
        if asset_id in used_ids:
            raise LimelightError(
                f"Image id {asset_id!r} is used by more than one image; give one of them an "
                "explicit id with add_image()"
            )
        used_ids.add(asset_id)

        package_path = (
            declared.path
            if declared is not None and declared.path is not None
            else image_package_path(images.prefix, resolved_source, converted)
        )
        assets.append(
            ImageAsset(
                id=asset_id,
                source_path=resolved_source,
                path=package_path,
                converted=converted,
                display_width=declared.display_width if declared is not None else None,
            )
        )
        packaged_paths[source] = package_path

    for declared in images.declared:
        if declared.source_path.resolve() not in used_sources:
            logger.warning(
                "add_image(id=%r) declared %s, but the story does not reference it. "
                "Check the path in the story matches the one declared.",
                declared.id,
                declared.source_path,
            )

    return assets, packaged_paths


def image_package_path(prefix: str, source: Path, converted: ConvertedImage) -> str:
    """Where a converted image lands in the package.

    Named from the source stem and a digest of the source bytes and the
    conversion settings, so two folders holding the same basename cannot
    collide, two references to one image share a file, and the name is
    stable across builds.
    """

    digest = hashlib.sha256(
        f"{converted.source_sha256}:{converted.max_width}:{converted.quality}".encode("utf-8")
    ).hexdigest()[:8]
    stem = _slugify_image_stem(source.stem)
    return f"{prefix}/{stem}-{digest}{converted.suffix}"


def bundled_font(font_id: str, family: str, faces: Sequence[BundledFontFace | tuple[str | Path, int, bool]], *,
                 licence: str | Path) -> tuple[manifest.Font, dict[str, Path]]:
    """A font the package carries (`LimelightProject.add_bundled_font`):
    its manifest entry, and its files by their path in the package."""
    resolved_faces: list[BundledFontFace] = []
    for face in faces:
        if not isinstance(face, BundledFontFace):
            path, weight, italic = face
            face = BundledFontFace(Path(path), int(weight), bool(italic))
        if not face.source_path.is_file():
            raise FileNotFoundError(face.source_path)
        if is_variable_font(face.source_path):
            raise ValueError(
                f"{face.source_path} is a variable font; bundle static instances, one file per weight"
            )
        resolved_faces.append(face)
    if not resolved_faces:
        raise ValueError(f"font {font_id!r} bundles no faces")
    licence_path = Path(licence)
    if not licence_path.is_file():
        raise FileNotFoundError(licence_path)
    folder = f"assets/fonts/{font_id}"
    files = {f"{folder}/{face.source_path.name}": face.source_path for face in resolved_faces}
    files[f"{folder}/{licence_path.name}"] = licence_path
    source = manifest.BundledSource(
        faces=tuple(
            manifest.BundledFace(path=f"{folder}/{face.source_path.name}",
                                 sha256_prefix8=hashlib.sha256(face.source_path.read_bytes()).hexdigest()[:8],
                                 weight=face.weight, italic=face.italic)
            for face in resolved_faces),
        licence=f"{folder}/{licence_path.name}")
    return manifest.Font(id=font_id, family=family, source=source), files
