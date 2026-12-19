"""Converting author-supplied images into the form a package ships.

A Limelight package bundles a converted copy of every image its story references
rather than the file the author edited. Converting rather than copying buys
three things:

* Size. A photograph off a phone is several thousand pixels wide, and no
  consumer of a story needs more than the print column can show.
* Safety. The packaged encodings are a closed set, so a format that can carry
  script never reaches the viewer. An SVG is refused if it holds script or
  refers to anything outside itself, then drawn by Typst to a PNG for the
  viewer. The checked SVG itself ships too, and only the PDF export, which is
  Typst again, places it.
* Privacy. A `.limelight` is signed and meant to be passed around. A photograph
  carries GPS coordinates and a camera serial number until something strips
  them.

Pillow is already in the dependency tree by way of matplotlib.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

# Wide enough for the print column: A4 less its margins is roughly 180mm, which
# at the 220 dpi figures are rasterised for is about 1560 pixels. The story
# panel lays out at 900 and the rich text PDF fallback at 540, so one packaged
# variant covers every consumer.
DEFAULT_MAX_WIDTH = 1600
DEFAULT_JPEG_QUALITY = 85

PNG = "png"
JPEG = "jpeg"
PACKAGED_FORMATS = (PNG, JPEG)

_SUFFIXES = {PNG: ".png", JPEG: ".jpg"}

# Part of each cached derivative's key: change it when the drawing changes.
SVG_CONVERTER_VERSION = "limelight-svg-derivatives-2"
MAX_SVG_PIXELS = 50_000_000

# Formats Pillow cannot open, listed so the failure names the real problem
# rather than surfacing a decoder error.
_UNSUPPORTED_SUFFIXES = {
    ".pdf": "PDF is not an image format; export the page to PNG first",
}


class ImageConversionError(Exception):
    """Raised when an image cannot be read or converted."""


@dataclass(frozen=True)
class ConvertedImage:
    """Reader image bytes, derivation details, and, from an SVG, the SVG to print."""

    data: bytes
    format: str
    width: int
    height: int
    source_sha256: str
    max_width: int
    quality: int | None
    svg_data: bytes | None = None

    @property
    def suffix(self) -> str:
        return _SUFFIXES[self.format]

    def sha256_prefix8(self) -> str:
        return hashlib.sha256(self.data).hexdigest()[:8]


def sha256_of_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def check_svg_is_safe(source: bytes) -> None:
    """Refuse an SVG that holds script, or refers to anything outside itself."""

    lowered_source = source.lower()
    if b"<!doctype" in lowered_source or b"<!entity" in lowered_source:
        raise ImageConversionError("SVG cannot declare a document type or entity")
    try:
        root = ET.fromstring(source)
    except ET.ParseError as error:
        raise ImageConversionError(f"SVG is not valid XML: {error}") from error
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        raise ImageConversionError("SVG source must have an svg root element")
    for element in root.iter():
        element_name = element.tag.rsplit("}", 1)[-1].lower()
        if element_name in {"script", "foreignobject"}:
            raise ImageConversionError(f"SVG cannot contain {element_name}")
        values = [*element.attrib.values(), element.text or "", element.tail or ""]
        for attribute_name, value in element.attrib.items():
            name = attribute_name.rsplit("}", 1)[-1].lower()
            if name.startswith("on"):
                raise ImageConversionError(f"SVG cannot contain event attribute {name!r}")
            if name in {"href", "src"} and value.strip() and not value.strip().startswith("#"):
                raise ImageConversionError("SVG cannot refer to an external resource")
        for value in values:
            if "@import" in value.lower():
                raise ImageConversionError("SVG cannot import an external stylesheet")
            for reference in re.findall(r"url\((.*?)\)", value, flags=re.IGNORECASE):
                target = reference.strip().strip("\"'")
                if not target.startswith("#"):
                    raise ImageConversionError("SVG cannot refer to an external resource")


def _render_svg(source: bytes, max_width: int) -> tuple[bytes, int, int]:
    """Draw safe SVG bytes to the reader's PNG, a pixel to a CSS pixel.

    Typst draws it, as it draws the SVG itself into the PDF, so the two agree
    on its size: a CSS pixel is 1/96 inch and a millimetre is a millimetre.
    """

    try:
        import typst
    except ImportError as error:
        raise ImageConversionError(f"SVG conversion needs Limelight's gui extra ({error})") from error
    if max_width <= 0:
        raise ImageConversionError(f"SVG max_width must be positive, got {max_width}")

    with tempfile.TemporaryDirectory(prefix="limelight-svg-") as directory:
        root = Path(directory)
        (root / "figure.svg").write_bytes(source)
        size_source = root / "size.typ"
        size_source.write_text(
            '#context [#metadata({let s = measure(image("figure.svg")); (width: s.width / 1pt, height: s.height / 1pt)}) <size>]',
            encoding="utf-8",
        )
        try:
            size = json.loads(typst.query(str(size_source), "<size>", field="value", one=True, root=str(root)))
        except typst.TypstError as error:
            raise ImageConversionError(f"SVG source could not be drawn: {error}") from error
        # A CSS pixel is three quarters of a point.
        source_width = size["width"] / 0.75
        source_height = size["height"] / 0.75
        if source_width < 0.5 or source_height < 0.5:
            raise ImageConversionError("SVG source has no usable dimensions")

        width = min(round(source_width), max_width)
        height = max(1, round(width * source_height / source_width))
        if width * height > MAX_SVG_PIXELS:
            raise ImageConversionError(
                f"SVG source renders to {width}x{height} pixels, over the {MAX_SVG_PIXELS}-pixel limit"
            )
        page_source = root / "page.typ"
        page_source.write_text(
            f"#set page(width: {width * 0.75}pt, height: {height * 0.75}pt, margin: 0pt, fill: none)\n"
            '#image("figure.svg", width: 100%, height: 100%, fit: "stretch")\n',
            encoding="utf-8",
        )
        try:
            png = typst.compile(str(page_source), format="png", ppi=96.0, root=str(root))
        except typst.TypstError as error:
            raise ImageConversionError(f"SVG source could not be drawn: {error}") from error
    return png, width, height


def _read_cached_image(path: Path) -> tuple[bytes, int, int] | None:
    if not path.is_file():
        return None
    image_data = path.read_bytes()
    try:
        with Image.open(io.BytesIO(image_data)) as image:
            image.load()
            width, height = image.size
    except OSError:
        return None
    return image_data, width, height


def _write_cache_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(data)
    try:
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _convert_svg(
    path: Path,
    *,
    max_width: int,
    format: str | None,
    quality: int | None,
) -> ConvertedImage:
    """Return the SVG's reader image, cached by source, renderer, and settings, and the SVG to print."""

    from .cachedir import cache_lock, resolve_cache_dir

    source = path.read_bytes()
    source_sha256 = hashlib.sha256(source).hexdigest()
    check_svg_is_safe(source)
    try:
        from typst import __version__ as typst_version
    except ImportError as error:
        raise ImageConversionError(f"SVG conversion needs Limelight's gui extra ({error})") from error
    encoded_format = PNG if format is None else format
    encoded_quality = None if encoded_format == PNG else DEFAULT_JPEG_QUALITY if quality is None else quality

    cache_key_source = "\0".join((SVG_CONVERTER_VERSION, typst_version, source_sha256, str(max_width)))
    cache_key = hashlib.sha256(cache_key_source.encode("utf-8")).hexdigest()
    cache_root = resolve_cache_dir() / "svg-derivatives"
    png_path = cache_root / f"{cache_key}.png"
    with cache_lock(resolve_cache_dir(), f"svg-derivative-{cache_key}"):
        cached_png = _read_cached_image(png_path)
        if cached_png is None:
            rendered_png, rendered_width, rendered_height = _render_svg(source, max_width)
            _write_cache_file(png_path, rendered_png)
            cached_png = (rendered_png, rendered_width, rendered_height)
        png_data, width, height = cached_png
        if encoded_format == PNG:
            image_data = png_data
        else:
            variant_source = f"{cache_key}\0{encoded_format}\0{encoded_quality}"
            variant_key = hashlib.sha256(variant_source.encode("utf-8")).hexdigest()
            image_path = cache_root / f"{variant_key}{_SUFFIXES[encoded_format]}"
            cached_image = _read_cached_image(image_path)
            if cached_image is None:
                with Image.open(io.BytesIO(png_data)) as opened:
                    image = _without_metadata(opened)
                background = Image.new("RGB", image.size, (255, 255, 255))
                rgba = image.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                buffer = io.BytesIO()
                background.save(buffer, format="JPEG", quality=encoded_quality, optimize=True)
                image_data = buffer.getvalue()
                _write_cache_file(image_path, image_data)
            else:
                image_data, width, height = cached_image
    return ConvertedImage(
        data=image_data,
        format=encoded_format,
        width=width,
        height=height,
        source_sha256=source_sha256,
        max_width=max_width,
        quality=encoded_quality,
        svg_data=source,
    )


def _packaged_format(image: Image.Image, source_format: str | None) -> str:
    """Choose the packaged encoding for an image.

    The rule is deliberately about what the image needs rather than what it
    depicts: transparency has to survive, a JPEG stays a JPEG rather than being
    re-encoded into a larger PNG, and everything else becomes PNG. A heuristic
    guessing "photograph" from pixel content would be unpredictable, and an
    author who disagrees can say so explicitly.
    """

    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        return PNG
    if source_format == "JPEG":
        return JPEG
    return PNG


def _without_metadata(image: Image.Image) -> Image.Image:
    """Copy the pixels into a fresh image, leaving every metadata chunk behind.

    Pillow carries `info` through `copy()`, and several plugins write parts of
    it back out on save. Rebuilding from raw pixel bytes is the one approach
    that cannot leak a field nobody thought to clear.
    """

    return Image.frombytes(image.mode, image.size, image.tobytes())


def convert_image(
    source_path: str | Path,
    *,
    max_width: int = DEFAULT_MAX_WIDTH,
    format: str | None = None,
    quality: int | None = None,
) -> ConvertedImage:
    """Read an image and return the derivatives a package should ship.

    The image is oriented according to its EXIF rotation, stripped of all
    metadata, and downscaled if it is wider than ``max_width``. It is never
    upscaled: a small diagram stays the size it was drawn. An SVG also returns
    itself, to print, and its drawings are cached by source and settings.
    """

    path = Path(source_path)
    if not path.is_file():
        raise ImageConversionError(f"Image {str(path)!r} does not exist")

    unsupported = _UNSUPPORTED_SUFFIXES.get(path.suffix.lower())
    if unsupported is not None:
        raise ImageConversionError(f"Cannot package {str(path)!r}: {unsupported}")

    if format is not None and format not in PACKAGED_FORMATS:
        raise ImageConversionError(
            f"Unsupported packaged image format {format!r}; expected one of {', '.join(PACKAGED_FORMATS)}"
        )

    if path.suffix.lower() == ".svg":
        return _convert_svg(path, max_width=max_width, format=format, quality=quality)

    source_sha256 = sha256_of_file(path)

    try:
        with Image.open(path) as opened:
            source_format = opened.format
            oriented = ImageOps.exif_transpose(opened)
            image = _without_metadata(oriented)
    except OSError as error:
        raise ImageConversionError(f"Could not read image {str(path)!r}: {error}") from error

    packaged_format = format if format is not None else _packaged_format(image, source_format)

    if image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.Resampling.LANCZOS)

    if packaged_format == JPEG and image.mode not in ("RGB", "L"):
        # JPEG has no alpha channel, and an image that reaches here with one
        # was asked for explicitly, so the transparent areas become white.
        background = Image.new("RGB", image.size, (255, 255, 255))
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        image = background

    buffer = io.BytesIO()
    if packaged_format == JPEG:
        encoded_quality = DEFAULT_JPEG_QUALITY if quality is None else quality
        image.save(buffer, format="JPEG", quality=encoded_quality, optimize=True)
    else:
        encoded_quality = None
        image.save(buffer, format="PNG", optimize=True)

    return ConvertedImage(
        data=buffer.getvalue(),
        format=packaged_format,
        width=image.width,
        height=image.height,
        source_sha256=source_sha256,
        max_width=max_width,
        quality=encoded_quality,
    )
