from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from limelight.images import DEFAULT_MAX_WIDTH, ImageConversionError, convert_image


@pytest.fixture
def photo(tmp_path: Path) -> Path:
    """A wide JPEG carrying the sort of metadata a camera adds."""

    path = tmp_path / "photo.jpg"
    image = Image.new("RGB", (4032, 3024), (120, 90, 60))
    exif = Image.Exif()
    exif[271] = "ACME Phone"
    exif[272] = "Model X"
    exif[305] = "Camera Software 1.0"
    image.save(path, exif=exif, quality=90)
    return path


@pytest.fixture
def diagram(tmp_path: Path) -> Path:
    path = tmp_path / "diagram.png"
    Image.new("RGBA", (200, 120), (10, 20, 30, 128)).save(path)
    return path


def test_a_wide_photograph_is_downscaled(photo: Path) -> None:
    converted = convert_image(photo)

    assert converted.width == DEFAULT_MAX_WIDTH
    assert converted.height == 1200
    assert converted.format == "jpeg"


def test_a_small_image_is_never_upscaled(diagram: Path) -> None:
    converted = convert_image(diagram)

    assert (converted.width, converted.height) == (200, 120)


def test_metadata_does_not_survive_conversion(photo: Path) -> None:
    converted = convert_image(photo)

    packaged = Image.open(io.BytesIO(converted.data))
    assert dict(packaged.getexif()) == {}


def test_transparency_forces_png(diagram: Path) -> None:
    assert convert_image(diagram).format == "png"


def test_the_packaged_format_can_be_overridden(diagram: Path) -> None:
    converted = convert_image(diagram, format="jpeg", quality=70)

    assert converted.format == "jpeg"
    assert converted.quality == 70


def test_identity_is_the_source_not_the_packaged_bytes(photo: Path) -> None:
    # Two conversions of one file agree about the source, so a build cache and
    # the rolling-build hash both key off something an encoder cannot change.
    first = convert_image(photo)
    second = convert_image(photo, max_width=800)

    assert first.source_sha256 == second.source_sha256
    assert first.max_width != second.max_width


def test_a_rotated_photograph_is_uprighted(tmp_path: Path) -> None:
    path = tmp_path / "rotated.jpg"
    image = Image.new("RGB", (400, 200), (30, 60, 90))
    exif = Image.Exif()
    # Orientation 6 is the "rotate 90 clockwise to view" a phone writes when it
    # is held on its side. The pixels are unrotated until something applies it.
    exif[274] = 6
    image.save(path, exif=exif)

    converted = convert_image(path)

    assert (converted.width, converted.height) == (200, 400)


SVG_DIAGRAM = (
    "<svg xmlns='http://www.w3.org/2000/svg' width='120' height='60'>"
    "<rect width='60' height='60' fill='#336699'/></svg>"
)


def _svg(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "diagram.svg"
    path.write_text(body, encoding="utf-8")
    return path


def test_an_svg_becomes_a_png_and_ships_itself_to_print(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("typst")
    monkeypatch.setenv("LIMELIGHT_CACHE_FOLDER", str(tmp_path / "cache"))

    converted = convert_image(_svg(tmp_path, SVG_DIAGRAM))

    assert (converted.format, converted.width, converted.height) == ("png", 120, 60)
    with Image.open(io.BytesIO(converted.data)) as image:
        assert image.size == (120, 60)
        assert image.convert("RGBA").getpixel((10, 10)) == (0x33, 0x66, 0x99, 255)
        assert image.convert("RGBA").getpixel((100, 10))[3] == 0
    assert converted.svg_data == SVG_DIAGRAM.encode("utf-8")


def test_an_svg_is_a_pixel_to_a_css_pixel_and_never_wider_than_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("typst")
    monkeypatch.setenv("LIMELIGHT_CACHE_FOLDER", str(tmp_path / "cache"))
    in_millimetres = (
        "<svg xmlns='http://www.w3.org/2000/svg' width='50.8mm' height='25.4mm'><rect width='9' height='9'/></svg>"
    )
    view_box_only = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 300 100'><rect width='9' height='9'/></svg>"

    def size(body: str) -> tuple[int, int]:
        converted = convert_image(_svg(tmp_path, body))
        return converted.width, converted.height

    # 50.8mm is two inches, 192 CSS pixels.
    assert size(in_millimetres) == (192, 96)
    assert size(view_box_only) == (300, 100)
    narrowed = convert_image(_svg(tmp_path, view_box_only), max_width=150)
    assert (narrowed.width, narrowed.height) == (150, 50)
    with Image.open(io.BytesIO(narrowed.data)) as image:
        assert image.size == (150, 50)


def test_an_svg_is_drawn_once_and_then_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("typst")
    from limelight import images

    monkeypatch.setenv("LIMELIGHT_CACHE_FOLDER", str(tmp_path / "cache"))
    svg = _svg(tmp_path, SVG_DIAGRAM)
    first = convert_image(svg)
    monkeypatch.setattr(images, "_render_svg", lambda *args: pytest.fail("drawn again"))

    assert convert_image(svg) == first
    assert convert_image(svg, format="jpeg").data.startswith(b"\xff\xd8")


def test_a_qt_application_can_start_after_an_svg_is_drawn(tmp_path: Path) -> None:
    # In a process of its own: the test run may already hold a QApplication.
    pytest.importorskip("typst")
    pytest.importorskip("PySide6")
    svg = _svg(tmp_path, SVG_DIAGRAM)
    script = f"""
import sys
from limelight.images import convert_image
convert_image({str(svg)!r})
from PySide6.QtWidgets import QApplication, QLabel
application = QApplication([])
label = QLabel("drawn")
print(type(application).__name__)
"""
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "LIMELIGHT_CACHE_FOLDER": str(tmp_path / "cache")}
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=environment, timeout=120)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "QApplication"


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        ("<script>1</script>", "cannot contain script"),
        ("<foreignObject/>", "cannot contain foreignobject"),
        ("<rect onclick='x()'/>", "event attribute"),
        ("<image href='https://example.org/a.png'/>", "external resource"),
        ("<rect style='fill: url(https://example.org/a)'/>", "external resource"),
        ("<style>@import 'a.css';</style>", "external stylesheet"),
        ("<rect>", "not valid XML"),
    ],
)
def test_an_svg_that_could_run_or_fetch_anything_is_refused(tmp_path: Path, content: str, problem: str) -> None:
    with pytest.raises(ImageConversionError, match=problem):
        convert_image(_svg(tmp_path, f"<svg xmlns='http://www.w3.org/2000/svg'>{content}</svg>"))


def test_a_pdf_source_is_refused_with_an_explanation(tmp_path: Path) -> None:
    pdf = tmp_path / "page.pdf"
    pdf.write_bytes(b"%PDF-1.7")

    with pytest.raises(ImageConversionError, match="export the page to PNG"):
        convert_image(pdf)


def test_a_missing_file_names_itself(tmp_path: Path) -> None:
    with pytest.raises(ImageConversionError, match="does not exist"):
        convert_image(tmp_path / "nope.png")


def test_an_unknown_packaged_format_is_refused(diagram: Path) -> None:
    with pytest.raises(ImageConversionError, match="Unsupported packaged image format"):
        convert_image(diagram, format="webp")
