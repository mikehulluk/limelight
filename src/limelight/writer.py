from __future__ import annotations

import builtins
import hashlib
import json
import logging
import math
import re
import shutil
from collections import Counter
import dataclasses
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

import seriessource as ss

from .images import (
    DEFAULT_MAX_WIDTH,
    ConvertedImage,
    ImageConversionError,
    convert_image,
)
from .geometry import (
    DEFAULT_BLOCK_GAP_MM,
    DEFAULT_FIGURE_GAP_MM,
    DEFAULT_HEADING_GAP_AFTER_MM,
    DEFAULT_HEADING_GAP_BEFORE_MM,
    DEFAULT_PAGE_HEIGHT_MM,
    DEFAULT_PAGE_MARGIN_MM,
    DEFAULT_PAGE_WIDTH_MM,
)
from .metadata import METADATA_TYPES, MetadataError, parse_metadata_value
from .datasets import Dataset, HdfArraySpec, array, as_dataset, csv_dataset, hdf_array, hdf_dataset, read_dataset, save_dataset, write_dataset  # noqa: F401 - the writer API
from .reader import PACKAGE_SUFFIXES, ZIP_SUFFIXES
from .signing import DocumentSignature, sign_document
from .story_syntax import code_tokens_json
from .typography import (
    REGULAR,
    SyntaxStyle,
    TextStyle,
    Typography,
    builtin_fonts,
    is_variable_font,
)
from .story_markdown import (
    ImageWidthError,
    numbered_story_items,
    resolve_cross_references,
    rewrite_image_destinations,
    story_image_references,
    unknown_story_figure_views,
    unparsed_attribute_text,
)

logger = logging.getLogger(__name__)

# The Dhall types a manifest is written against. They ship inside the package
# so that an installed limelight can write one, and are copied into every
# package so that a package stands on its own.
LANGUAGE_REFERENCE_DIR = Path(__file__).resolve().parent / "language-reference"

# Where a package holds its datasets: `datasets/<id>.ssrec`, each beside its files.
DATASETS_FOLDER = "datasets"


def dataset_path(dataset_id: str) -> str:
    """A dataset's `.ssrec` in a package."""
    return f"{DATASETS_FOLDER}/{dataset_id}.ssrec"


# Names a package had before seriessource (15.2): refused, not written as a plain folder.
_RETIRED_SUFFIXES = (".local", ".llds", ".lldsf")


def write_datasets(datasets: Iterable[Dataset], package_root: Path, *, bundle: bool) -> list[str]:
    """Writes each dataset as `datasets/<id>.ssrec` in `package_root`, its
    files copied beside it, verified, with `bundle` (`datasets.save_dataset`);
    returns their paths."""
    folder = package_root / DATASETS_FOLDER
    written = []
    for dataset in datasets:
        folder.mkdir(parents=True, exist_ok=True)
        save_dataset(dataset.spec, folder, dataset.id, bundle=bundle)
        written.append(dataset_path(dataset.id))
    return written


def summary_statistics(values: Sequence[float]) -> dict[str, float]:
    """Compute min/max/mean/sd (population standard deviation) for `values`.

    Intended for precomputing small summary tables at example-build time -
    the result is ordinary Python data meant to be written straight into an
    array()/TableViewSpec, not evaluated by any Limelight runtime transform.
    """
    if not values:
        raise ValueError("summary_statistics requires at least one value")
    count = len(values)
    mean = sum(values) / count
    variance = sum((value - mean) ** 2 for value in values) / count
    return {
        "min": min(values),
        "max": max(values),
        "mean": mean,
        "sd": math.sqrt(variance),
    }


# Line separators that str.splitlines honours but json.dumps leaves alone once
# ensure_ascii is off; written raw they would break the manifest's indentation.
_ESCAPED_LINE_SEPARATORS = {ord(c): f"\\u{ord(c):04x}" for c in "\x85\u2028\u2029"}


def _quote(value: str) -> str:
    # Dhall shares JSON's escapes but not its surrogate pairs, so characters
    # outside the basic plane must be written as themselves (the file is
    # UTF-8), and "${" would otherwise start an interpolation.
    quoted = json.dumps(value, ensure_ascii=False).translate(_ESCAPED_LINE_SEPARATORS)
    return quoted.replace("${", "\\${")


def _column_ref(table_id: str, column: str) -> str:
    return f"{table_id}['{column}']"


def _dhall_bool(value: bool) -> str:
    return "True" if value else "False"


def _dhall_float(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError(f"Dhall cannot represent non-finite float {value!r}")

    rendered = format(float(value), ".12g")
    if "e" not in rendered.lower() and "." not in rendered:
        rendered += ".0"
    return rendered


def _indent(text: str, spaces: int) -> str:
    prefix = " " * spaces
    return "\n".join(prefix + line if line else line for line in text.splitlines())


def _field(prefix: str, name: str, value: str, indent: int) -> str:
    if "\n" not in value:
        return f"{' ' * indent}{prefix} {name} = {value}"

    return f"{' ' * indent}{prefix} {name} =\n{_indent(value, indent + 2)}"


def _record(fields: Sequence[tuple[str, str]], indent: int = 0) -> str:
    if not fields:
        return "{}"

    lines = [" " * indent + "{ " + f"{fields[0][0]} = "]
    first_value = fields[0][1]
    if "\n" in first_value:
        lines[0] = " " * indent + "{ " + fields[0][0] + " ="
        lines.append(_indent(first_value, indent + 2))
    else:
        lines[0] += first_value

    for name, value in fields[1:]:
        lines.append(_field(",", name, value, indent))

    lines.append(" " * indent + "}")
    return "\n".join(lines)


def _list(items: Sequence[str], item_type: str, indent: int = 0) -> str:
    if not items:
        return f"[] : List {item_type}"

    lines = [" " * indent + "["]
    for index, item in enumerate(items):
        prefix = "," if index else ""
        if "\n" in item:
            lines.append(" " * indent + f"{prefix} " + item.splitlines()[0])
            for line in item.splitlines()[1:]:
                lines.append(" " * (indent + 2) + line)
        else:
            lines.append(" " * indent + f"{prefix} {item}")
    lines.append(" " * indent + "]")
    return "\n".join(lines)


def _code_tokens_path(code_id: str) -> str:
    from .story_syntax import CODE_TOKENS_DIR

    return f"{CODE_TOKENS_DIR}/{code_id}.json"


def _optional_text(value: str | None) -> str:
    return f"Some {_quote(value)}" if value is not None else "None Text"


def _optional_display_text(value: str | None) -> str:
    return f"Some {_quote(value)}" if value is not None else "None Limelight.DisplayText"


def _optional_text_list(values: Sequence[str] | None) -> str:
    if values is None:
        return "None (List Text)"
    return f"Some {_list([_quote(value) for value in values], 'Text')}"


def _optional_axis_group_id(value: str | None) -> str:
    return f"Some {_quote(value)}" if value is not None else "None Limelight.AxisGroupId"




@dataclass(frozen=True)
class PageGeometry:
    """The page a story is laid out on.

    ``width_mm`` and ``height_mm`` describe the whole page with the margins
    inside them, so A4 is 210 by 297 with a 15mm ``margin_lr_mm`` and a 180mm
    text column. ``margin_lr_mm`` is the space either side of the column and
    ``margin_tb_mm`` the space above and below it. ``None`` means "not a
    physical measurement": a width fills whatever the document is shown in,
    and a height runs as long as the content.
    """

    width_mm: float | None = DEFAULT_PAGE_WIDTH_MM
    height_mm: float | None = DEFAULT_PAGE_HEIGHT_MM
    margin_lr_mm: float = DEFAULT_PAGE_MARGIN_MM
    margin_tb_mm: float = DEFAULT_PAGE_MARGIN_MM

    @classmethod
    def paged(
        cls,
        *,
        width_mm: float = DEFAULT_PAGE_WIDTH_MM,
        height_mm: float = DEFAULT_PAGE_HEIGHT_MM,
        margin_lr_mm: float = DEFAULT_PAGE_MARGIN_MM,
        margin_tb_mm: float = DEFAULT_PAGE_MARGIN_MM,
    ) -> "PageGeometry":
        """A page of a fixed size, broken across pages like A4."""

        return cls(
            width_mm=width_mm,
            height_mm=height_mm,
            margin_lr_mm=margin_lr_mm,
            margin_tb_mm=margin_tb_mm,
        )

    @classmethod
    def continuous(
        cls,
        *,
        width_mm: float = DEFAULT_PAGE_WIDTH_MM,
        margin_lr_mm: float = DEFAULT_PAGE_MARGIN_MM,
        margin_tb_mm: float = DEFAULT_PAGE_MARGIN_MM,
    ) -> "PageGeometry":
        """A fixed column that runs as long as the content."""

        return cls(
            width_mm=width_mm,
            height_mm=None,
            margin_lr_mm=margin_lr_mm,
            margin_tb_mm=margin_tb_mm,
        )

    @classmethod
    def fluid(
        cls,
        *,
        margin_lr_mm: float = DEFAULT_PAGE_MARGIN_MM,
        margin_tb_mm: float = DEFAULT_PAGE_MARGIN_MM,
    ) -> "PageGeometry":
        """Fills whatever it is shown in, and runs as long as the content."""

        return cls(
            width_mm=None,
            height_mm=None,
            margin_lr_mm=margin_lr_mm,
            margin_tb_mm=margin_tb_mm,
        )

    def render(self) -> str:
        width = (
            f"Limelight.PageWidth.millimetres {_dhall_float(self.width_mm)}"
            if self.width_mm is not None
            else "Limelight.PageWidth.viewport"
        )
        height = (
            f"Limelight.PageHeight.millimetres {_dhall_float(self.height_mm)}"
            if self.height_mm is not None
            else "Limelight.PageHeight.continuous"
        )
        return _record(
            [
                ("width", width),
                ("height", height),
                ("marginLR", _dhall_float(self.margin_lr_mm)),
                ("marginTB", _dhall_float(self.margin_tb_mm)),
            ]
        )


# The resolution of a figure's preview raster. One standard value, in place of
# a dpi picked ad hoc per figure; named like images.DEFAULT_MAX_WIDTH.
DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI = 150


@dataclass(frozen=True)
class FigureContext:
    """What a figure needs to render itself before there is necessarily a project to ask.

    ``page`` sizes a preview to the column it will sit in, ``typography``
    makes it look like the finished figure rather than matplotlib's defaults,
    ``preview_dpi`` is the preview raster's resolution, and
    ``draft_watermark`` stamps the preview "DRAFT".

    The watermark is on whichever way the context was made: a preview is
    never the deliverable (the real rendering is drawn from the figure's
    spec and data), whether or not a project was in hand. Turn it off with
    ``dataclasses.replace(context, draft_watermark=False)``.

    Being plain data, one context can be declared once and imported by every
    figure script of a report that wants its previews to match its page.
    """

    page: PageGeometry = PageGeometry()
    typography: Typography = Typography()
    preview_dpi: int = DEFAULT_FIGURE_CONTEXT_PREVIEW_DPI
    draft_watermark: bool = True

    def __post_init__(self) -> None:
        if self.preview_dpi <= 0:
            raise ValueError(f"preview_dpi must be more than zero, not {self.preview_dpi}")

    @classmethod
    def default(cls) -> "FigureContext":
        """The context when nothing says otherwise: an A4 page and the built-in typography."""
        return cls()

    @classmethod
    def from_project(cls, project: "LimelightProject") -> "FigureContext":
        """The page and typography ``project`` uses, with the default dpi and watermark."""
        return cls(page=project.page, typography=project.typography)




@dataclass(frozen=True)
class StorySpacing:
    """The vertical rhythm of the column: how far apart its blocks sit.

    All in millimetres, like the page. Each gap is the whole distance between
    the two blocks it separates. ``block_gap_mm`` separates consecutive blocks
    of prose; ``figure_gap_mm`` sits above a figure, whether a figure view or
    a story image, and ``figure_gap_after_mm`` below it (``figure_gap_mm``
    again when unset); ``heading_gap_before_mm`` and ``heading_gap_after_mm``
    sit either side of a heading.
    """

    block_gap_mm: float = DEFAULT_BLOCK_GAP_MM
    figure_gap_mm: float = DEFAULT_FIGURE_GAP_MM
    heading_gap_before_mm: float = DEFAULT_HEADING_GAP_BEFORE_MM
    heading_gap_after_mm: float = DEFAULT_HEADING_GAP_AFTER_MM
    figure_gap_after_mm: float | None = None

    def render(self) -> str:
        return _record(
            [
                ("blockGap", _dhall_float(self.block_gap_mm)),
                ("figureGap", _dhall_float(self.figure_gap_mm)),
                ("figureGapAfter", _optional_double(self.figure_gap_after_mm)),
                ("headingGapBefore", _dhall_float(self.heading_gap_before_mm)),
                ("headingGapAfter", _dhall_float(self.heading_gap_after_mm)),
            ]
        )


@dataclass(frozen=True)
class FrontMatter:
    """Reader and PDF cover and contents pages, separate from the story."""

    cover_page: bool = False
    table_of_contents: bool = False
    table_of_figures: bool = False
    cover_label: str | None = None
    cover_date: str | None = None

    def render(self) -> str:
        return _record(
            [
                ("coverPage", _dhall_bool(self.cover_page)),
                ("tableOfContents", _dhall_bool(self.table_of_contents)),
                ("tableOfFigures", _dhall_bool(self.table_of_figures)),
                ("coverLabel", _optional_display_text(self.cover_label)),
                ("coverDate", _optional_display_text(self.cover_date)),
            ]
        )


@dataclass(frozen=True)
class BundledFontFace:
    """One static file of a font the package carries: one weight, upright or italic."""

    source_path: Path
    weight: int = REGULAR
    italic: bool = False


@dataclass
class Font:
    """A font the document's text can be set in, referenced by ``id`` from a TextStyle.

    Made through ``Project.add_builtin_font``, ``add_system_font`` or
    ``add_bundled_font`` rather than directly; the defaults a project starts
    with are the builtin faces the default typography names.
    """

    id: str
    family: str
    source: str
    faces: list[BundledFontFace] = field(default_factory=list)
    licence_path: Path | None = None
    package_prefix: str = "assets/fonts"

    def _face_package_path(self, face: BundledFontFace) -> str:
        return f"{self.package_prefix}/{self.id}/{face.source_path.name}"

    def _licence_package_path(self) -> str:
        assert self.licence_path is not None
        return f"{self.package_prefix}/{self.id}/{self.licence_path.name}"

    def write_files(self, package_root: Path) -> None:
        if self.source != "bundled":
            return
        for face in self.faces:
            target = package_root / self._face_package_path(face)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(face.source_path, target)
        assert self.licence_path is not None
        target = package_root / self._licence_package_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.licence_path, target)

    def render(self) -> str:
        if self.source == "bundled":
            faces = [
                _record(
                    [
                        ("path", _quote(self._face_package_path(face))),
                        ("sha256Prefix8", _quote(hashlib.sha256(face.source_path.read_bytes()).hexdigest()[:8])),
                        ("weight", str(face.weight)),
                        ("italic", _dhall_bool(face.italic)),
                    ]
                )
                for face in self.faces
            ]
            payload = _record(
                [
                    ("faces", _list(faces, "Limelight.FontFace")),
                    ("licence", _quote(self._licence_package_path())),
                ]
            )
            source = _constructor("Limelight.FontSource.bundled", payload)
        else:
            source = f"Limelight.FontSource.{self.source}"
        return _record(
            [
                ("id", _quote(self.id)),
                ("family", _quote(self.family)),
                ("source", source),
            ]
        )


def _render_text_style(style: TextStyle) -> str:
    return _record(
        [
            ("fonts", _list([_quote(font_id) for font_id in style.fonts], "Text")),
            ("sizePt", _dhall_float(style.size_pt)),
            ("weight", str(style.weight)),
            ("italic", _dhall_bool(style.italic)),
        ]
    )


def _render_syntax_style(style: SyntaxStyle) -> str:
    return _record(
        [
            ("name", _quote(style.name)),
            ("colour", _optional_text(style.colour)),
            ("weight", f"Some {style.weight}" if style.weight is not None else "None Natural"),
            ("italic", f"Some {_dhall_bool(style.italic)}" if style.italic is not None else "None Bool"),
        ]
    )


def _render_typography(typography: Typography) -> str:
    return _record(
        [
            ("lineHeight", _dhall_float(typography.line_height)),
            ("axisLabelPadPt", _dhall_float(typography.axis_label_pad_pt)),
            ("figureTitlePadPt", _dhall_float(typography.figure_title_pad_pt)),
            ("mathsScale", _dhall_float(typography.maths_scale)),
            ("mathsFont", _quote(typography.maths_font)),
            ("syntax", _list([_render_syntax_style(style) for style in typography.syntax], "Limelight.SyntaxStyle")),
            *[(name, _render_text_style(style)) for name, style in typography.styles().items()],
        ]
    )


@dataclass(frozen=True)
class SourceProvenance:
    origin: str | None = None
    release_date: str | None = None
    url: str | None = None

    def render(self) -> str:
        return _record(
            [
                ("origin", _optional_text(self.origin)),
                ("releaseDate", _optional_text(self.release_date)),
                ("url", _optional_text(self.url)),
            ]
        )


def _optional_provenance(provenance: SourceProvenance | None) -> str:
    if provenance is None:
        return "None Limelight.SourceProvenance"
    return f"Some\n{_indent(provenance.render(), 2)}"


def _render_document_signature(signature: DocumentSignature) -> str:
    return _record(
        [
            ("signer", _quote(signature.signer)),
            ("algorithm", f"Limelight.SignatureAlgorithm.{signature.algorithm}"),
            ("publicKey", _quote(signature.public_key_b64)),
            ("signature", _quote(signature.signature_b64)),
            ("signedDigest", _quote(signature.signed_digest)),
            ("signedAt", _optional_text(signature.signed_at)),
        ]
    )


def _render_signatures(signatures: Sequence[DocumentSignature]) -> str:
    return _list([_render_document_signature(signature) for signature in signatures], "Limelight.DocumentSignature")


def _sign_all(content: bytes, signers: Sequence[tuple[str, bytes]]) -> list[DocumentSignature]:
    return [sign_document(content, signer=name, private_key_bytes=private_key) for name, private_key in signers]


def _optional_double(value: float | None) -> str:
    return f"Some {_dhall_float(value)}" if value is not None else "None Double"


def _optional_bool(value: bool | None) -> str:
    return "None Bool" if value is None else ("Some True" if value else "Some False")


def _optional_natural(value: int | None) -> str:
    return f"Some {value}" if value is not None else "None Natural"


def _optional_integer(value: int | None) -> str:
    if value is None:
        return "None Integer"
    prefix = "+" if value >= 0 else ""
    return f"Some {prefix}{value}"


def _optional_expr(type_expr: str, expr: str | None) -> str:
    return f"Some ({expr})" if expr is not None else f"None {type_expr}"


def _constructor(name: str, payload: str | None = None) -> str:
    if payload is None:
        return name
    return f"{name}\n{_indent(payload, 2)}"


ALIGNMENTS = {"Left", "Center", "Right"}
FONT_STYLES = {"Bold", "Italic"}
AXIS_SCALES = {"Linear", "Log"}
MISSING_MARKERS = {"cross", "none"}
DRAW_STYLES = {"straight", "stepsPre", "stepsPost", "stepsMid"}
TRANSFORMS = {"identity"}


def _enum(dhall_type: str, choices: set[str], value: str) -> str:
    if value not in choices:
        raise ValueError(f"Unsupported {dhall_type} {value!r}; expected one of {', '.join(sorted(choices))}")
    return f"Limelight.{dhall_type}.{value}"


def _optional_enum(dhall_type: str, choices: set[str], value: str | None) -> str:
    if value is None:
        return f"None Limelight.{dhall_type}"
    return f"Some {_enum(dhall_type, choices, value)}"


@dataclass(frozen=True)
class AxisDataType:
    """An axis of a panel: the manifest's AxisSpec, with its dataType inside it.

    `label`, `share_group` and `id` are the AxisSpec's own; `kind`, `unit`,
    `calendar`, `scale` and `categories` are the AxisDataType it carries. An
    `id` left unset is named after the figure and the panel's place in it.
    """

    kind: str
    label: str | None = None
    unit: str | None = None
    calendar: str | None = None
    share_group: str | None = None
    scale: str = "Linear"
    id: str | None = None
    categories: tuple[str, ...] | None = None
    # True draws the axis from high to low (an image's row 0 at the top).
    inverted: bool | None = None

    @classmethod
    def continuous(
        cls,
        *,
        label: str | None = None,
        unit: str | None = None,
        share_group: str | None = None,
        scale: str = "Linear",
        id: str | None = None,
        inverted: bool | None = None,
    ) -> "AxisDataType":
        return cls("continuous", label=label, unit=unit, share_group=share_group, scale=scale, id=id,
                   inverted=inverted)

    @classmethod
    def discrete(
        cls,
        *,
        label: str | None = None,
        unit: str | None = None,
        share_group: str | None = None,
        id: str | None = None,
        categories: Sequence[str] | None = None,
        inverted: bool | None = None,
    ) -> "AxisDataType":
        """A discrete axis. `categories` fixes the order of its rows (or
        columns), and every value drawn on it must be one of them; left out,
        categories follow first appearance across the axes' artists."""
        if categories is not None:
            categories = tuple(categories)
            if not categories:
                raise ValueError("A discrete axis's categories must not be empty")
            duplicates = sorted(category for category, count in Counter(categories).items() if count > 1)
            if duplicates:
                raise ValueError(f"A discrete axis's categories repeat {duplicates!r}")
        return cls("discrete", label=label, unit=unit, share_group=share_group, id=id, categories=categories,
                   inverted=inverted)

    @classmethod
    def time_series(
        cls,
        *,
        label: str | None = None,
        calendar: str | None = None,
        share_group: str | None = None,
        id: str | None = None,
        inverted: bool | None = None,
    ) -> "AxisDataType":
        return cls("timeSeries", label=label, calendar=calendar, share_group=share_group, id=id, inverted=inverted)

    def render(self) -> str:
        if self.kind == "continuous":
            payload = _record(
                [
                    ("unit", f"Some {_quote(self.unit or '')}"),
                    ("scale", _enum("AxisScale", AXIS_SCALES, self.scale)),
                ]
            )
            return _constructor("Limelight.AxisDataType.continuous", payload)
        if self.kind == "discrete":
            payload = _record([("categories", _list([_quote(category) for category in self.categories or ()], "Text"))])
            return _constructor("Limelight.AxisDataType.discrete", payload)
        if self.kind == "timeSeries":
            payload = _record([("calendar", f"Some {_quote(self.calendar or '')}")])
            return _constructor("Limelight.AxisDataType.timeSeries", payload)

        raise ValueError(f"Unsupported axis data type {self.kind!r}")


def _axis_spec(default_id: str, axis_data_type: AxisDataType) -> str:
    return _record(
        [
            ("id", _quote(axis_data_type.id or default_id)),
            ("label", _optional_display_text(axis_data_type.label)),
            ("shareGroup", _optional_axis_group_id(axis_data_type.share_group)),
            ("inverted", _optional_bool(axis_data_type.inverted)),
            ("dataType", axis_data_type.render()),
        ]
    )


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
class ImageWidth:
    """How wide an image is drawn, in millimetres or as a percent of the column.

    This is layout, not packaging: an image can be stored at 1600px for print
    quality and drawn at 40mm. Use `ImageWidth.millimetres` or
    `ImageWidth.percent` rather than constructing one directly.
    """

    millimetres_value: float | None = None
    percent_value: float | None = None

    @classmethod
    def millimetres(cls, value: float) -> "ImageWidth":
        return cls(millimetres_value=value)

    @classmethod
    def percent(cls, value: float) -> "ImageWidth":
        return cls(percent_value=value)

    def render(self) -> str:
        if self.millimetres_value is not None:
            value, unit = self.millimetres_value, "millimetres"
        elif self.percent_value is not None:
            value, unit = self.percent_value, "percent"
        else:
            raise ValueError("ImageWidth must be millimetres or percent")
        return _record(
            [
                ("value", _dhall_float(value)),
                ("unit", f"Limelight.ImageWidthUnit.{unit}"),
            ]
        )


def _optional_image_width(value: "ImageWidth | None") -> str:
    if value is None:
        return "None Limelight.ImageWidth"
    return f"Some\n{_indent(value.render(), 2)}"


@dataclass(frozen=True)
class _DeclaredImage:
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
    display_width: "ImageWidth | None"
    provenance: "SourceProvenance | None"
    signers: tuple[tuple[str, bytes], ...]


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
    display_width: "ImageWidth | None" = None
    provenance: SourceProvenance | None = None
    signatures: list[DocumentSignature] = field(default_factory=list)

    @property
    def svg_path(self) -> str | None:
        if self.converted.svg_data is None:
            return None
        return Path(self.path).with_suffix(".svg").as_posix()

    def file_fingerprints(self) -> list[tuple[str, str]]:
        fingerprints = [(self.path, self.converted.sha256_prefix8())]
        if self.converted.svg_data is not None:
            fingerprints.append((self.svg_path, hashlib.sha256(self.converted.svg_data).hexdigest()[:8]))
        return fingerprints

    def write_asset_file(self, package_root: Path) -> None:
        target = package_root / self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.converted.data)
        if self.converted.svg_data is not None:
            (package_root / self.svg_path).write_bytes(self.converted.svg_data)

    def render(self) -> str:
        derivation = _record(
            [
                ("sourceName", _quote(self.source_path.name)),
                ("sourceSha256", _quote(self.converted.source_sha256)),
                ("maxWidth", str(self.converted.max_width)),
                ("quality", _optional_natural(self.converted.quality)),
            ]
        )
        return _record(
            [
                ("id", _quote(self.id)),
                ("path", _quote(self.path)),
                ("format", _constructor(f"Limelight.ImageFormat.{self.converted.format}")),
                ("displayWidth", _optional_image_width(self.display_width)),
                ("fileFingerprints", _list(
                    [
                        _record(
                            [
                                ("path", _quote(path)),
                                ("sha256Prefix8", _quote(prefix)),
                            ]
                        )
                        for path, prefix in self.file_fingerprints()
                    ],
                    "Limelight.SourceFileFingerprint",
                )),
                ("derivedFrom", f"Some\n{_indent(derivation, 2)}"),
                ("provenance", _optional_provenance(self.provenance)),
                ("signatures", _render_signatures(self.signatures)),
            ]
        )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class LineArtist:
    array: str
    label: str | None = None
    id: str | None = None
    data: str | None = None
    alpha: float | None = None
    x: str | None = None
    color: str | None = None
    # "-" (default), "--", "-." or ":"; or "none", to draw the markers alone.
    linestyle: str | None = None
    linewidth: float | None = None
    # "straight" (default), "stepsPre", "stepsPost" or "stepsMid": how samples are joined.
    draw_style: str | None = None
    marker: str | None = None
    # "cross" (default) or "none": how a missing (null/NaN) sample is shown.
    missing_marker: str | None = None
    # Shades the area between the line and `fill_baseline` (0 by default).
    # Pair with draw_style="stepsPost" and narrow, regularly-spaced samples
    # for a histogram look, each sample held as a rectangle to the next.
    fill_color: str | None = None
    fill_alpha: float | None = None
    fill_baseline: float | None = None
    visible_when: "TextControlParameterMatch | None" = None


@dataclass
class ScatterArtist:
    array: str
    label: str | None = None
    id: str | None = None
    data: str | None = None
    x: str | None = None
    color_by: str | None = None
    size_by: str | None = None
    color: str | None = None
    marker: str | None = None
    alpha: float | None = None
    # Every marker's area in points squared (24 when unset), unless size_by
    # gives one per point.
    size: float | None = None
    # A numeric color_by draws a colour bar unless colorbar=False, labelled
    # color_label (the color_by column's name when unset).
    colorbar: bool | None = None
    color_label: str | None = None
    # Each marker's outline: white and 0.45pt wide when unset. Set
    # edge_width=0.0 (or edge_color matching color) for a dense scatter
    # with no visible edge between overlapping markers.
    edge_color: str | None = None
    edge_width: float | None = None
    visible_when: "TextControlParameterMatch | None" = None


Frame = tuple[float, float, float, float]
"""A panel's exact place in its figure: (left, bottom, width, height), each a
fraction of the figure, as matplotlib's `add_axes` takes them."""


@dataclass(frozen=True)
class FigureSize:
    """How big a figure is drawn in the story and on the page.

    `width` is millimetres or a percent of the text column, as for an image;
    left unset, the figure fills the column. `aspect` is height over width;
    left unset, it follows from how many panels are stacked.
    """

    width: ImageWidth | None = None
    aspect: float | None = None

    def render(self) -> str:
        return _record(
            [
                ("width", _optional_image_width(self.width)),
                ("aspect", _optional_double(self.aspect)),
            ]
        )


def _optional_figure_size(value: "FigureSize | None") -> str:
    if value is None:
        return "None Limelight.FigureSize"
    return f"Some\n{_indent(value.render(), 2)}"


def _optional_frame(value: Frame | None) -> str:
    if value is None:
        return "None Limelight.Frame"
    left, bottom, width, height = value
    frame = _record(
        [
            ("left", _dhall_float(left)),
            ("bottom", _dhall_float(bottom)),
            ("width", _dhall_float(width)),
            ("height", _dhall_float(height)),
        ]
    )
    return f"Some\n{_indent(frame, 2)}"


@dataclass
class Panel:
    """One panel of a figure: the AxesSpec the manifest carries, in Python.

    Every field of an `AxesSpec` is here. The artists are the panel's
    `actions` of the `AddData` kind, one list per kind of artist, and
    `actions` itself takes the rest - the limits and decorators the
    `axes_action_*` helpers build. `data` and `x` are the dataset and the x
    column the artists on this panel plot against unless one names its own,
    so a panel says them once and a panel showing another dataset differs
    from its neighbours in that one line.

    `lines` takes a shorthand as well as a LineArtist: an array name, or an
    (array, label) pair.

    Panels without a `frame` are stacked top to bottom in the order they are
    given, each `height` tall relative to the others (all 1 by default); a
    `frame` places the panel exactly instead and takes it out of the stack.
    Panels whose x-axes name no `share_group` pan and zoom together, as one
    figure; give a panel's `x_axis` a `share_group` of its own to take it
    out of that, which is what side-by-side panels usually want. Y-axes are
    linked only when their `y_axis` names the same `share_group`.
    """

    lines: Sequence["str | tuple[str, str] | LineArtist"] = ()
    scatters: Sequence["ScatterArtist"] = ()
    stems: Sequence["StemArtist"] = ()
    time_series: Sequence["TimeSeriesArtist"] = ()
    # Drawn first, under the panel's other artists.
    images: Sequence["ImageArtist"] = ()
    # Limits and decorators: what an AxesAction can be besides AddData.
    actions: Sequence["AxesAction"] = ()
    x_axis: "AxisDataType | None" = None
    y_axis: "AxisDataType | None" = None
    title: str | None = None
    caption: str | None = None
    data: str | None = None
    x: str | None = None
    id: str | None = None
    height: float | None = None
    frame: Frame | None = None
    # False leaves the panel's legend out; unset, it has one whenever an
    # artist on it is labelled.
    legend: bool | None = None

    @property
    def has_artists(self) -> bool:
        return bool(self.lines or self.scatters or self.stems or self.time_series or self.images)


def _to_lines(items: Sequence["str | tuple[str, str] | LineArtist"]) -> list["LineArtist"]:
    lines: list[LineArtist] = []
    for item in items:
        if isinstance(item, LineArtist):
            lines.append(item)
        elif isinstance(item, tuple):
            lines.append(LineArtist(array=item[0], label=item[1]))
        else:
            lines.append(LineArtist(array=item, label=item))
    return lines


@dataclass
class TimeSeriesArtist:
    data: str
    array: str
    id: str | None = None
    label: str | None = None
    target_buckets: int | None = None
    color: str | None = None
    fill_color: str | None = None
    fill_alpha: float | None = None
    # "cross" (default) or "none": how a missing sample is shown in the raw view.
    missing_marker: str | None = None
    visible_when: "TextControlParameterMatch | None" = None
    # The manifest's only Transform today; named here so the field is the
    # artist's rather than the renderer's assumption.
    transform: str = "identity"


IMAGE_SCALES = {"linear", "log"}
IMAGE_INTERPOLATIONS = {"nearest", "auto"}
IMAGE_ASPECTS = {"auto", "equal"}


@dataclass
class ImageArtist:
    """An image of a dataset (a recording's `images`, doc/seriessource.md
    section 18), each cell coloured by its value: its columns across the
    panel's x axis and its rows up its y axis, placed by the image's
    coordinates. An image file's row 0 is its top: draw it upright with
    `inverted=True` on the panel's y axis.

    `colormap` is one of `pfig.COLORMAPS` (`viridis` when unset), or for a
    category image `tab10` or `tab20`. `vmin`/`vmax` default to the image's
    finite minimum and maximum; `scale="log"` needs `vmin`. A colour bar is
    drawn unless `colorbar=False`, labelled `color_label` (the image's label
    and unit when unset). Missing cells (NaN, and values <= 0 on a log
    scale) are drawn in `missing_color`, transparent when unset."""

    data: str
    image: str
    label: str | None = None
    id: str | None = None
    colormap: str | None = None
    vmin: float | None = None
    vmax: float | None = None
    scale: str | None = None
    colorbar: bool | None = None
    color_label: str | None = None
    # "nearest" (default) or "auto": antialiased when there are more cells than pixels.
    interpolation: str | None = None
    # "auto" (default) or "equal": one unit as long across as up.
    aspect: str | None = None
    alpha: float | None = None
    missing_color: str | None = None
    visible_when: "TextControlParameterMatch | None" = None


@dataclass
class StemArtist:
    array: str
    label: str | None = None
    id: str | None = None
    data: str | None = None
    x: str | None = None
    baseline: float | None = None
    color: str | None = None
    visible_when: "TextControlParameterMatch | None" = None


@dataclass(frozen=True)
class TextOption:
    value: str
    label: str

    def render(self) -> str:
        return _record([("value", _quote(self.value)), ("label", _quote(self.label))])


@dataclass(frozen=True)
class ControlParameterDataType:
    expression: str
    # What the expression says, kept to be read back: the default as given,
    # and a discrete parameter's option values (whose first is the default
    # when none is given).
    default: Any = None
    options: tuple[str, ...] = ()

    @property
    def effective_default(self) -> Any:
        """The value the parameter starts at: its default, else a discrete one's first option."""
        if self.default is not None:
            return self.default
        return self.options[0] if self.options else None

    @classmethod
    def discrete(
        cls,
        *,
        options: Sequence[TextOption | tuple[str, str]],
        default: str | None = None,
    ) -> "ControlParameterDataType":
        normalized_options = [
            option if isinstance(option, TextOption) else TextOption(value=option[0], label=option[1])
            for option in options
        ]
        if not normalized_options:
            raise ValueError("Discrete control parameters must define at least one option")
        option_values = {option.value for option in normalized_options}
        if default is not None and default not in option_values:
            raise ValueError(f"Default {default!r} is not a discrete control parameter option")
        payload = _record(
            [
                ("options", _list([option.render() for option in normalized_options], "Limelight.TextOption")),
                ("default", _optional_text(default)),
            ]
        )
        return cls(
            _constructor("Limelight.ControlParameterDataType.discrete", payload),
            default=default,
            options=tuple(option.value for option in normalized_options),
        )

    @classmethod
    def integer(
        cls,
        *,
        default: int | None = None,
        min: int | None = None,
        max: int | None = None,
    ) -> "ControlParameterDataType":
        _validate_ordered_bounds("integer control parameter", default, min, max)
        payload = _record(
            [
                ("integerDefault", _optional_integer(default)),
                ("integerMin", _optional_integer(min)),
                ("integerMax", _optional_integer(max)),
            ]
        )
        return cls(_constructor("Limelight.ControlParameterDataType.integer", payload), default=default)

    @classmethod
    def float(
        cls,
        *,
        default: float | None = None,
        min: float | None = None,
        max: float | None = None,
    ) -> "ControlParameterDataType":
        _validate_ordered_bounds("float control parameter", default, min, max)
        payload = _record(
            [
                ("floatDefault", _optional_double(default)),
                ("floatMin", _optional_double(min)),
                ("floatMax", _optional_double(max)),
            ]
        )
        return cls(_constructor("Limelight.ControlParameterDataType.float", payload), default=default)

    @classmethod
    def time(
        cls,
        *,
        default: str | None = None,
        min: str | None = None,
        max: str | None = None,
    ) -> "ControlParameterDataType":
        payload = _record(
            [
                ("timeDefault", _optional_text(default)),
                ("timeMin", _optional_text(min)),
                ("timeMax", _optional_text(max)),
            ]
        )
        return cls(_constructor("Limelight.ControlParameterDataType.time", payload), default=default)

    def render(self) -> str:
        return self.expression


def _validate_ordered_bounds(
    label: str,
    default: int | float | None,
    minimum: int | float | None,
    maximum: int | float | None,
) -> None:
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError(f"{label} min {minimum!r} is greater than max {maximum!r}")
    if default is not None and minimum is not None and default < minimum:
        raise ValueError(f"{label} default {default!r} is less than min {minimum!r}")
    if default is not None and maximum is not None and default > maximum:
        raise ValueError(f"{label} default {default!r} is greater than max {maximum!r}")


@dataclass(frozen=True)
class ControlParameter:
    id: str
    label: str
    data_type: ControlParameterDataType

    @classmethod
    def discrete(
        cls, *, id: str, label: str, options: Sequence["TextOption | tuple[str, str]"], default: str | None = None
    ) -> "ControlParameter":
        """A dropdown's parameter, made without a project: declare it once, in a
        module the figure scripts and the report both import."""
        return cls(id=id, label=label, data_type=ControlParameterDataType.discrete(options=options, default=default))

    @classmethod
    def integer(
        cls, *, id: str, label: str, default: int | None = None, min: int | None = None, max: int | None = None
    ) -> "ControlParameter":
        return cls(id=id, label=label, data_type=ControlParameterDataType.integer(default=default, min=min, max=max))

    @classmethod
    def float(
        cls, *, id: str, label: str, default: float | None = None, min: float | None = None, max: float | None = None
    ) -> "ControlParameter":
        return cls(id=id, label=label, data_type=ControlParameterDataType.float(default=default, min=min, max=max))

    @classmethod
    def time(
        cls, *, id: str, label: str, default: str | None = None, min: str | None = None, max: str | None = None
    ) -> "ControlParameter":
        return cls(id=id, label=label, data_type=ControlParameterDataType.time(default=default, min=min, max=max))

    def dropdown(self, *, id: str | None = None, label: str | None = None) -> "DropdownCtrlSpec":
        """A dropdown that sets this parameter, for a figure's form. The figure
        brings the parameter with it; `id` is `<parameter id>-control` unless given."""
        return DropdownCtrlSpec(id=id or f"{self.id}-control", control_parameter=self.id, label=label, parameter=self)

    def slider(self, *, id: str | None = None, label: str | None = None) -> "SliderCtrlSpec":
        """A slider that sets this parameter, for a figure's form. The figure
        brings the parameter with it; `id` is `<parameter id>-control` unless given."""
        return SliderCtrlSpec(id=id or f"{self.id}-control", control_parameter=self.id, label=label, parameter=self)

    def when(self, value: str) -> "TextControlParameterMatch":
        """The match `visible_when=` takes: shown while this parameter is `value`.

        The match keeps the parameter, so a captured figure that uses it knows
        the parameter - its default, for the preview - and its package carries it.
        """
        options = self.data_type.options
        if options and value not in options:
            raise ValueError(f"{value!r} is not an option of control parameter {self.id!r}: {', '.join(options)}")
        return TextControlParameterMatch(control_parameter=self.id, value=value, parameter=self)

    def render(self) -> str:
        return _record(
            [
                ("id", _quote(self.id)),
                ("label", _quote(self.label)),
                ("dataType", self.data_type.render()),
            ]
        )


@dataclass(frozen=True)
class TextControlParameterMatch:
    control_parameter: str
    value: str
    # The parameter itself, when the match came from `ControlParameter.when`:
    # not part of the manifest (a figure package lists its parameters).
    parameter: "ControlParameter | None" = field(default=None, compare=False, repr=False)

    def render(self) -> str:
        return _record([("controlParameter", _quote(self.control_parameter)), ("value", _quote(self.value))])


@dataclass(frozen=True)
class DropdownCtrlSpec:
    id: str
    control_parameter: str
    label: str | None = None
    # The parameter itself, when the control came from `ControlParameter.dropdown`:
    # the figure it is on brings it to the project. Not part of the manifest.
    parameter: "ControlParameter | None" = field(default=None, compare=False, repr=False)

    def render(self) -> str:
        payload = _record(
            [
                ("id", _quote(self.id)),
                ("controlParameter", _quote(self.control_parameter)),
                ("label", _optional_display_text(self.label)),
            ]
        )
        return _constructor("Limelight.FormCtrlSpec.dropdown", payload)


@dataclass(frozen=True)
class SliderCtrlSpec:
    id: str
    control_parameter: str
    label: str | None = None
    # The parameter itself, when the control came from `ControlParameter.slider`:
    # the figure it is on brings it to the project. Not part of the manifest.
    parameter: "ControlParameter | None" = field(default=None, compare=False, repr=False)

    def render(self) -> str:
        payload = _record(
            [
                ("id", _quote(self.id)),
                ("controlParameter", _quote(self.control_parameter)),
                ("label", _optional_display_text(self.label)),
            ]
        )
        return _constructor("Limelight.FormCtrlSpec.slider", payload)


@dataclass
class FormSpec:
    """A figure's form of controls: the FormSpec the manifest carries, in Python.

    `controls` are the dropdowns and sliders that edit the project's control
    parameters. A figure can carry more than one form - a group per thing
    being controlled - and each has its own `title`, `caption` and `id`. A
    `frame` places the form in figure coordinates the way a panel's does.
    """

    controls: Sequence[DropdownCtrlSpec | SliderCtrlSpec] = ()
    title: str | None = None
    caption: str | None = None
    id: str | None = None
    frame: Frame | None = None

    def render(self, *, default_id: str) -> str:
        return _record(
            [
                ("id", _quote(self.id or default_id)),
                ("frame", _optional_frame(self.frame)),
                ("title", _optional_display_text(self.title)),
                ("caption", _optional_display_text(self.caption)),
                ("controls", _list([control.render() for control in self.controls], "Limelight.FormCtrlSpec")),
            ]
        )


@dataclass
class FigureSpec:
    """A figure: its panels, and the maps, forms and table views beside them.

    The manifest's FigureSpec, field for field. `panels` is its `axesSpecs`
    and `forms` its `formSpecs`, each in order, and each entry is the whole
    record the manifest carries: a figure that is one plot is a figure with
    one Panel. A `Figure` holds one of these, and `Figure.line` builds the
    single-panel case. `caption` is shown with the figure; `list_caption`, when
    set, is shown in the table of figures instead.
    """

    id: str
    title: str
    panels: list[Panel] = field(default_factory=list)
    caption: str | None = None
    size: FigureSize | None = None
    map_specs: list["MapSpec"] = field(default_factory=list)
    table_views: list["TableViewSpec"] = field(default_factory=list)
    forms: list[FormSpec] = field(default_factory=list)
    list_caption: str | None = None

    def panel_ids(self) -> list[str]:
        """The id of each panel, in order, as the manifest will carry it.

        What a FigureViewAction aims at; a panel that named its own `id` has
        that one, and the rest are named after the figure.
        """

        return [
            panel.id or panel_axes_id(self.id, number) for number, panel in enumerate(self.panels, start=1)
        ]

    def _artist_actions(self, panel: Panel) -> list[str]:
        """The panel's artists, each as an `AddData` action.

        An artist says which dataset and x column it plots; where it does
        not, the panel's stand in.
        """

        default_data = panel.data
        default_x = panel.x
        actions: list[str] = []

        for image in panel.images:
            payload = _record(
                [
                    ("id", _quote(image.id or f"{image.image}-image")),
                    ("image", _quote(_column_ref(image.data, image.image))),
                    ("label", _optional_display_text(image.label)),
                    ("colormap", _optional_text(image.colormap)),
                    ("vmin", _optional_double(image.vmin)),
                    ("vmax", _optional_double(image.vmax)),
                    ("scale", _optional_enum("ImageScale", IMAGE_SCALES, image.scale)),
                    ("colorbar", _optional_bool(image.colorbar)),
                    ("colorLabel", _optional_display_text(image.color_label)),
                    ("interpolation", _optional_enum("ImageInterpolation", IMAGE_INTERPOLATIONS, image.interpolation)),
                    ("aspect", _optional_enum("ImageAspect", IMAGE_ASPECTS, image.aspect)),
                    ("alpha", _optional_double(image.alpha)),
                    ("missingColor", _optional_text(image.missing_color)),
                    ("visibleWhen", _optional_expr(
                        "Limelight.TextControlParameterMatch",
                        image.visible_when.render() if image.visible_when is not None else None,
                    )),
                ]
            )
            plot_artist = _constructor("Limelight.PlotArtist.image", payload)
            actions.append(_constructor("Limelight.AxesAction.AxesActionAddData", f"({plot_artist})"))

        for line in _to_lines(panel.lines):
            artist_id = line.id or f"{line.array}-line"
            data = line.data or default_data
            x_column = line.x or default_x
            x_override = _column_ref(data, x_column) if x_column else None
            visible_when = line.visible_when.render() if line.visible_when is not None else None
            payload = _record(
                [
                    ("id", _quote(artist_id)),
                    ("y", _quote(_column_ref(data, line.array))),
                    ("label", _optional_display_text(line.label)),
                    ("alpha", _optional_double(line.alpha)),
                    ("xOverride", _optional_text(x_override)),
                    ("color", _optional_text(line.color)),
                    ("linestyle", _optional_text(line.linestyle)),
                    ("linewidth", _optional_double(line.linewidth)),
                    ("drawStyle", _optional_enum("DrawStyle", DRAW_STYLES, line.draw_style)),
                    ("missingMarker", _optional_enum("MissingMarker", MISSING_MARKERS, line.missing_marker)),
                    ("marker", _optional_text(line.marker)),
                    ("fillColor", _optional_text(line.fill_color)),
                    ("fillAlpha", _optional_double(line.fill_alpha)),
                    ("fillBaseline", _optional_double(line.fill_baseline)),
                    ("visibleWhen", _optional_expr("Limelight.TextControlParameterMatch", visible_when)),
                ]
            )
            plot_artist = _constructor("Limelight.PlotArtist.line", payload)
            actions.append(_constructor("Limelight.AxesAction.AxesActionAddData", f"({plot_artist})"))

        for scatter in panel.scatters:
            artist_id = scatter.id or f"{scatter.array}-points"
            data = scatter.data or default_data
            x_column = scatter.x or default_x
            payload = _record(
                [
                    ("id", _quote(artist_id)),
                    ("x", _quote(_column_ref(data, x_column))),
                    ("y", _quote(_column_ref(data, scatter.array))),
                    ("label", _optional_display_text(scatter.label)),
                    ("colorBy", _optional_text(_column_ref(data, scatter.color_by) if scatter.color_by else None)),
                    ("sizeBy", _optional_text(_column_ref(data, scatter.size_by) if scatter.size_by else None)),
                    ("color", _optional_text(scatter.color)),
                    ("marker", _optional_text(scatter.marker)),
                    ("alpha", _optional_double(scatter.alpha)),
                    ("size", _optional_double(scatter.size)),
                    ("colorbar", _optional_bool(scatter.colorbar)),
                    ("colorLabel", _optional_display_text(scatter.color_label)),
                    ("edgeColor", _optional_text(scatter.edge_color)),
                    ("edgeWidth", _optional_double(scatter.edge_width)),
                    ("visibleWhen", _optional_expr(
                        "Limelight.TextControlParameterMatch",
                        scatter.visible_when.render() if scatter.visible_when is not None else None,
                    )),
                ]
            )
            plot_artist = _constructor("Limelight.PlotArtist.scatter", payload)
            actions.append(_constructor("Limelight.AxesAction.AxesActionAddData", f"({plot_artist})"))

        for stem in panel.stems:
            artist_id = stem.id or f"{stem.array}-stem"
            data = stem.data or default_data
            x_column = stem.x or default_x
            payload = _record(
                [
                    ("id", _quote(artist_id)),
                    ("x", _quote(_column_ref(data, x_column))),
                    ("y", _quote(_column_ref(data, stem.array))),
                    ("label", _optional_display_text(stem.label)),
                    ("baseline", _dhall_float(stem.baseline if stem.baseline is not None else 0.0)),
                    ("color", _optional_text(stem.color)),
                    ("visibleWhen", _optional_expr(
                        "Limelight.TextControlParameterMatch",
                        stem.visible_when.render() if stem.visible_when is not None else None,
                    )),
                ]
            )
            plot_artist = _constructor("Limelight.PlotArtist.stem", payload)
            actions.append(_constructor("Limelight.AxesAction.AxesActionAddData", f"({plot_artist})"))

        for time_series in panel.time_series:
            artist_id = time_series.id or f"{time_series.array}-timeseries"
            visible_when = time_series.visible_when.render() if time_series.visible_when is not None else None
            payload = _record(
                [
                    ("id", _quote(artist_id)),
                    ("y", _quote(_column_ref(time_series.data, time_series.array))),
                    ("label", _optional_display_text(time_series.label)),
                    ("transform", _enum("Transform", TRANSFORMS, time_series.transform)),
                    ("targetBuckets", _optional_natural(time_series.target_buckets)),
                    ("color", _optional_text(time_series.color)),
                    ("fillColor", _optional_text(time_series.fill_color)),
                    ("fillAlpha", _optional_double(time_series.fill_alpha)),
                    ("missingMarker", _optional_enum("MissingMarker", MISSING_MARKERS, time_series.missing_marker)),
                    ("visibleWhen", _optional_expr("Limelight.TextControlParameterMatch", visible_when)),
                ]
            )
            plot_artist = _constructor("Limelight.PlotArtist.timeSeries", payload)
            actions.append(_constructor("Limelight.AxesAction.AxesActionAddData", f"({plot_artist})"))

        actions.extend(_axes_action_from_value(action).render() for action in panel.actions)
        return actions

    def _render_panel(self, panel: Panel, *, number: int) -> str:
        """One panel as an AxesSpec. `number` is its place in the figure, from 1."""

        suffix = "" if number == 1 else str(number)
        panel_id = panel.id or panel_axes_id(self.id, number)
        x_axis = panel.x_axis or AxisDataType.continuous(label=panel.x)
        y_axis = panel.y_axis or AxisDataType.continuous(label="Value")
        return _record(
            [
                ("id", _quote(panel_id)),
                ("frame", _optional_frame(panel.frame)),
                ("heightRatio", _optional_double(panel.height)),
                ("legend", _optional_bool(panel.legend)),
                ("title", _optional_display_text(panel.title)),
                ("caption", _optional_display_text(panel.caption)),
                ("xAxis", _axis_spec(f"{self.id}-x{suffix}-axis", x_axis)),
                ("yAxis", _axis_spec(f"{self.id}-y{suffix}-axis", y_axis)),
                ("actions", _list(self._artist_actions(panel), "Limelight.AxesAction")),
            ]
        )

    def render(self) -> str:
        axes_specs = [
            self._render_panel(panel, number=number) for number, panel in enumerate(self.panels, start=1)
        ]

        form_specs = [
            form.render(default_id=f"{self.id}-controls{'' if number == 1 else number}")
            for number, form in enumerate(self.forms, start=1)
        ]

        return _record(
            [
                ("id", _quote(self.id)),
                ("title", _quote(self.title)),
                ("caption", _optional_display_text(self.caption)),
                ("listCaption", _optional_display_text(self.list_caption)),
                ("size", _optional_figure_size(self.size)),
                ("axesSpecs", _list(axes_specs, "Limelight.AxesSpec")),
                ("mapSpecs", _list([map_spec.render() for map_spec in self.map_specs], "Limelight.MapSpec")),
                ("formSpecs", _list(form_specs, "Limelight.FormSpec")),
                (
                    "tableViewSpecs",
                    _list([table_view.render() for table_view in self.table_views], "Limelight.TableViewSpec"),
                ),
            ]
        )


@dataclass(frozen=True)
class MapAction:
    expression: str
    # Files the action draws from, which the report copies in: each a path in
    # the package, and the file on disk it is copied from.
    files: tuple[tuple[str, Path], ...] = field(default=(), compare=False, repr=False)

    def render(self) -> str:
        return self.expression


def _map_action_from_value(value: Any) -> MapAction:
    if isinstance(value, MapAction):
        return value
    if isinstance(value, str):
        return MapAction(value)
    raise ValueError(f"Unsupported map action value {value!r}")


def map_action_set_limits(
    *,
    longitude_lower: float,
    longitude_upper: float,
    latitude_lower: float,
    latitude_upper: float,
) -> MapAction:
    limit = _record(
        [
            ("longitudeLower", _dhall_float(longitude_lower)),
            ("longitudeUpper", _dhall_float(longitude_upper)),
            ("latitudeLower", _dhall_float(latitude_lower)),
            ("latitudeUpper", _dhall_float(latitude_upper)),
        ]
    )
    return MapAction(_constructor("Limelight.MapAction.MapActionSetLimits", limit))


def map_action_add_dataset_scatter(
    *,
    id: str,
    data: str,
    longitude: str,
    latitude: str,
    label: str | None = None,
    color_by: str | None = None,
    size_by: str | None = None,
) -> MapAction:
    scatter = _record(
        [
            ("id", _quote(id)),
            ("longitude", _quote(_column_ref(data, longitude))),
            ("latitude", _quote(_column_ref(data, latitude))),
            ("label", _optional_display_text(label)),
            ("colorBy", _optional_text(_column_ref(data, color_by) if color_by else None)),
            ("sizeBy", _optional_text(_column_ref(data, size_by) if size_by else None)),
        ]
    )
    return MapAction(_constructor("Limelight.MapAction.MapActionAddDatasetScatter", scatter))


def map_action_add_geojson_layer(
    *,
    id: str,
    file: str | Path,
    label: str | None = None,
    fill: str | None = "#eeeeee",
    stroke: str | None = "#888888",
    alpha: float | None = 0.75,
) -> MapAction:
    """A layer of GeoJSON shapes drawn under the map's points. `file` is the
    GeoJSON on disk; writing the report copies it in, as `data/<its name>`."""
    source = Path(file)
    path = f"data/{source.name}"
    layer = _record(
        [
            ("id", _quote(id)),
            ("path", _quote(path)),
            ("label", _optional_display_text(label)),
            ("fill", _optional_text(fill)),
            ("stroke", _optional_text(stroke)),
            ("alpha", _optional_double(alpha)),
        ]
    )
    return MapAction(_constructor("Limelight.MapAction.MapActionAddGeoJsonLayer", layer), files=((path, source),))


@dataclass(frozen=True)
class MapSpec:
    id: str
    actions: list[MapAction | str]
    title: str | None = None
    caption: str | None = None
    frame: Frame | None = None

    def render(self) -> str:
        return _record(
            [
                ("id", _quote(self.id)),
                ("frame", _optional_frame(self.frame)),
                ("title", _optional_display_text(self.title)),
                ("caption", _optional_display_text(self.caption)),
                ("actions", _list([_map_action_from_value(value).render() for value in self.actions], "Limelight.MapAction")),
            ]
        )


@dataclass(frozen=True)
class ColumnWidth:
    """How wide a table column is: fitted to its content, fixed, or a share of what is left."""

    expression: str

    @classmethod
    def auto(cls) -> "ColumnWidth":
        return cls("Limelight.ColumnWidth.auto")

    @classmethod
    def mm(cls, width_mm: float) -> "ColumnWidth":
        if not width_mm > 0:
            raise ValueError(f"A column's width must be positive, got {width_mm!r} mm")
        return cls(_constructor("Limelight.ColumnWidth.mm", _record([("widthMm", _dhall_float(width_mm))])))

    @classmethod
    def share(cls, share: float = 1.0) -> "ColumnWidth":
        if not share > 0:
            raise ValueError(f"A column's share must be positive, got {share!r}")
        return cls(_constructor("Limelight.ColumnWidth.share", _record([("widthShare", _dhall_float(share))])))

    def render(self) -> str:
        return self.expression


@dataclass(frozen=True)
class ColumnFormat:
    column: str
    alignment: str | None = None
    format: str | None = None
    width: ColumnWidth | None = None

    def render(self) -> str:
        return _record(
            [
                ("column", _quote(self.column)),
                ("alignment", _optional_enum("Alignment", ALIGNMENTS, self.alignment)),
                ("format", _optional_text(self.format)),
                (
                    "width",
                    "None Limelight.ColumnWidth" if self.width is None else f"Some ({self.width.render()})",
                ),
            ]
        )


@dataclass(frozen=True)
class CellStyleRule:
    styles: list[str]
    row: int | None = None
    column: int | None = None

    def render(self) -> str:
        return _record(
            [
                (
                    "selector",
                    _record(
                        [
                            ("row", _optional_natural(self.row)),
                            ("column", _optional_natural(self.column)),
                        ]
                    ),
                ),
                (
                    "styles",
                    _list([_enum("FontStyle", FONT_STYLES, style) for style in self.styles], "Limelight.FontStyle"),
                ),
            ]
        )


@dataclass(frozen=True)
class TableViewSpec:
    id: str
    data: str
    columns: list[str] | None = None
    title: str | None = None
    caption: str | None = None
    frame: Frame | None = None
    # How many rows are shown; None leaves the viewer's default (2000).
    row_limit: int | None = None
    column_formats: list[ColumnFormat] = field(default_factory=list)
    header_style: list[str] = field(default_factory=list)
    cell_styles: list[CellStyleRule] = field(default_factory=list)

    def render(self) -> str:
        return _record(
            [
                ("id", _quote(self.id)),
                ("frame", _optional_frame(self.frame)),
                ("title", _optional_display_text(self.title)),
                ("caption", _optional_display_text(self.caption)),
                ("data", _quote(self.data)),
                ("columns", _optional_text_list(self.columns)),
                ("rowLimit", _optional_natural(self.row_limit)),
                (
                    "columnFormats",
                    _list([column_format.render() for column_format in self.column_formats], "Limelight.ColumnFormat"),
                ),
                (
                    "headerStyle",
                    _list([_enum("FontStyle", FONT_STYLES, style) for style in self.header_style], "Limelight.FontStyle"),
                ),
                (
                    "cellStyles",
                    _list([cell_style.render() for cell_style in self.cell_styles], "Limelight.CellStyleRule"),
                ),
            ]
        )


@dataclass
class FigureView:
    id: str | None
    ref: str
    actions: list["FigureViewAction | str"] = field(default_factory=list)

    def render(self) -> str:
        if self.id is None:
            raise ValueError("FigureView must have an id before rendering")
        return _record(
            [
                ("id", _quote(self.id)),
                ("ref", _quote(self.ref)),
                (
                    "actions",
                    _list(
                        [_figure_view_action_from_value(value).render() for value in self.actions],
                        "Limelight.FigureViewAction",
                    ),
                ),
            ]
        )


@dataclass(frozen=True)
class FigureViewAction:
    ref: str
    action: "AxesAction | str"

    def render(self) -> str:
        return _record(
            [
                ("ref", _quote(self.ref)),
                ("action", _axes_action_from_value(self.action).render()),
            ]
        )


def _figure_view_action_from_value(value: Any) -> FigureViewAction:
    if isinstance(value, FigureViewAction):
        return value
    if isinstance(value, str):
        return RawFigureViewAction(value)
    if isinstance(value, Mapping):
        axes_ref = value.get("ref")
        action = value.get("action")
        if isinstance(axes_ref, str) and action is not None:
            return FigureViewAction(ref=axes_ref, action=_axes_action_from_value(action))
    raise ValueError(f"Unsupported figure view action value {value!r}")


@dataclass(frozen=True)
class RawFigureViewAction:
    expression: str

    def render(self) -> str:
        return self.expression


@dataclass(frozen=True)
class AxesAction:
    expression: str

    def render(self) -> str:
        return self.expression


def _axes_action_from_value(value: Any) -> AxesAction:
    if isinstance(value, AxesAction):
        return value
    if isinstance(value, str):
        return AxesAction(value)
    raise ValueError(f"Unsupported axes action value {value!r}")


def axes_action_set_x_limits(lower: float | str, upper: float | str) -> AxesAction:
    """Show x from `lower` to `upper`: numbers, or ISO dates on a time axis."""
    return AxesAction(_constructor("Limelight.AxesAction.AxesActionSetLimits", f"({_axis_limit('x', lower, upper)})"))


def axes_action_set_y_limits(lower: float | str, upper: float | str) -> AxesAction:
    """Show y from `lower` to `upper`: numbers, or ISO dates on a time axis."""
    return AxesAction(_constructor("Limelight.AxesAction.AxesActionSetLimits", f"({_axis_limit('y', lower, upper)})"))


def axes_action_add_axis_window_decorator(
    *,
    lower: float | str,
    upper: float | str,
    label: str | None = None,
    color: str | None = None,
    alpha: float | None = None,
    linewidth: float | None = None,
) -> AxesAction:
    """A vertical line (`lower == upper`) or band between two x values: numbers,
    or ISO dates on a time axis."""
    decorator = _record(
        [
            ("xLimit", _axis_limit("x", lower, upper)),
            ("floatingLabel", _optional_display_text(label)),
            ("color", _optional_text(color)),
            ("alpha", _optional_double(alpha)),
            ("linewidth", _optional_double(linewidth)),
        ]
    )
    return AxesAction(
        _constructor(
            "Limelight.AxesAction.AxesActionAddDecorator",
            f"({_constructor('Limelight.AxesDecorator.AxesDecoratorVSpan', decorator)})",
        )
    )


def axes_action_add_y_axis_window_decorator(
    *,
    lower: float | str,
    upper: float | str,
    label: str | None = None,
    color: str | None = None,
    alpha: float | None = None,
    linewidth: float | None = None,
) -> AxesAction:
    """Like `axes_action_add_axis_window_decorator`, but a horizontal line
    (`lower == upper`) or band at a y value/range instead of a vertical one."""

    decorator = _record(
        [
            ("yLimit", _axis_limit("y", lower, upper)),
            ("floatingLabel", _optional_display_text(label)),
            ("color", _optional_text(color)),
            ("alpha", _optional_double(alpha)),
            ("linewidth", _optional_double(linewidth)),
        ]
    )
    return AxesAction(
        _constructor(
            "Limelight.AxesAction.AxesActionAddDecorator",
            f"({_constructor('Limelight.AxesDecorator.AxesDecoratorHSpan', decorator)})",
        )
    )


def _moment_text(value: str) -> str:
    """A bound on a time axis as the format writes a time: a day
    ("2024-01-01") is its start in UTC ("2024-01-01T00:00:00Z"), where the
    viewer always drew it; anything else is kept as given."""
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return value
    return f"{day.isoformat()}T00:00:00Z" if len(value) == 10 else value


def _axis_limit(axis: str, lower: float | str, upper: float | str) -> str:
    """An AxisLimit for one axis: UTC-time when the bounds are ISO date strings,
    float otherwise."""

    if isinstance(lower, str) or isinstance(upper, str):
        if not (isinstance(lower, str) and isinstance(upper, str)):
            raise TypeError(f"{axis}-axis bounds must both be dates or both be numbers, got {lower!r} and {upper!r}")
        lower, upper = _moment_text(lower), _moment_text(upper)
        return _constructor(
            f"Limelight.AxisLimit.AxisLimit{axis.upper()}UtcTime",
            _record([(f"{axis}Start", _quote(lower)), (f"{axis}End", _quote(upper))]),
        )
    return _constructor(
        f"Limelight.AxisLimit.AxisLimit{axis.upper()}Float",
        _record([(f"{axis}Lower", _dhall_float(lower)), (f"{axis}Upper", _dhall_float(upper))]),
    )


def axes_action_add_rect_decorator(
    *,
    x_lower: float | str,
    x_upper: float | str,
    y_lower: float | str,
    y_upper: float | str,
    label: str | None = None,
    color: str | None = None,
    alpha: float | None = None,
) -> AxesAction:
    """A shaded box between the given bounds, drawn over the data without
    changing the axes' limits. Bounds on a time axis are ISO date strings;
    anywhere else they are numbers."""

    decorator = _record(
        [
            ("xLimit", _axis_limit("x", x_lower, x_upper)),
            ("yLimit", _axis_limit("y", y_lower, y_upper)),
            ("floatingLabel", _optional_display_text(label)),
            ("color", _optional_text(color)),
            ("alpha", _optional_double(alpha)),
        ]
    )
    return AxesAction(
        _constructor(
            "Limelight.AxesAction.AxesActionAddDecorator",
            f"({_constructor('Limelight.AxesDecorator.AxesDecoratorRect', decorator)})",
        )
    )


def axes_action_add_annotation(
    arrow: PlotArrow,
    *,
    label: str | None = None,
    color: str | None = None,
    label_offset: tuple[float, float] | None = None,
    label_at: str | None = None,
) -> AxesAction:
    """An arrow from `arrow.start` to `arrow.end`, or a labelled point when
    they are equal. Its label is written at the arrow's start, or with
    `label_at="middle"` halfway along it."""
    if label_at not in (None, "start", "middle"):
        raise ValueError(f"label_at is 'start' or 'middle', not {label_at!r}")
    offset_dx, offset_dy = label_offset if label_offset is not None else (None, None)
    decorator = _record(
        [
            ("arrow", arrow.render()),
            ("label", _optional_display_text(label)),
            ("color", _optional_text(color)),
            ("labelAt", _optional_text(label_at)),
            ("labelOffsetDx", _optional_double(offset_dx)),
            ("labelOffsetDy", _optional_double(offset_dy)),
        ]
    )
    return AxesAction(
        _constructor(
            "Limelight.AxesAction.AxesActionAddDecorator",
            f"({_constructor('Limelight.AxesDecorator.AxesDecoratorAnnotation', decorator)})",
        )
    )


def panel_axes_id(figure_id: str, panel: int = 1) -> str:
    """The id a figure's `panel`th AxesSpec is given when the Panel names none.

    Panels are numbered from 1, as they are drawn: the first is
    `<figure>-plot` and the rest `<figure>-plot2`, `-plot3` and so on.
    """

    if panel < 1:
        raise ValueError(f"Panel number {panel!r} must be 1 or more")
    return f"{figure_id}-plot{'' if panel == 1 else panel}"


def _figure_view_action(figure_id: str, action: AxesAction | str, *, panel: int = 1) -> FigureViewAction:
    """An action for one panel of a figure, the first unless `panel` says otherwise.

    A panel given an `id` of its own is aimed at by that id, which
    `FigureSpec.panel_ids` reports: `FigureViewAction(ref=..., action=...)`.
    """

    return FigureViewAction(ref=panel_axes_id(figure_id, panel), action=action)


class FigureViewBuilder:
    """A chainable builder for one FigureView of a figure already added to a
    project - a zoom window, a shaded region, a reference line, layered on
    top of the base figure's own panels without re-describing the data.

    Each call appends a `FigureViewAction` targeting `panel` (the first,
    unless said otherwise) and returns `self`, so a view reads as one
    expression:

        view = figure_view_builder("dt-scatter-zoom", id="dt-scatter-zoom-c1") \\
            .xlim(1.5, 2.2) \\
            .shade_regions(regions, colors=STEP_COLORS, y=(0.0, y_max)) \\
            .hline(1.0, label="1.0s", color="#888888", alpha=0.5, linewidth=0.9)

    A figure package carries it (`views=[view]`), or a report adds it with
    `project.add_figure_view(view)`; the story places it as
    `@figure(dt-scatter-zoom-c1)`.

    `shade_regions`/`shade`/`vline`/`hline` all accept `panel=` for a
    multi-panel figure; `shade_regions` clips to whatever `xlim` last set on
    this view unless its own `x=` overrides that.
    """

    def __init__(self, figure_id: str, *, id: str | None = None) -> None:
        self.figure_id = figure_id
        self.id = id
        self.actions: list[FigureViewAction] = []
        self._x_window: tuple[float, float] | None = None

    def _add(self, action: AxesAction, panel: int) -> "FigureViewBuilder":
        self.actions.append(_figure_view_action(self.figure_id, action, panel=panel))
        return self

    def xlim(self, lower: float | str, upper: float | str, *, panel: int = 1) -> "FigureViewBuilder":
        """Show x from `lower` to `upper`: numbers, or ISO dates on a time axis."""
        if not isinstance(lower, str):
            self._x_window = (lower, upper)
        return self._add(axes_action_set_x_limits(lower, upper), panel)

    def ylim(self, lower: float | str, upper: float | str, *, panel: int = 1) -> "FigureViewBuilder":
        return self._add(axes_action_set_y_limits(lower, upper), panel)

    def vline(
        self,
        x: float | str,
        *,
        label: str | None = None,
        color: str | None = None,
        alpha: float | None = None,
        linewidth: float | None = None,
        panel: int = 1,
    ) -> "FigureViewBuilder":
        return self._add(
            axes_action_add_axis_window_decorator(lower=x, upper=x, label=label, color=color, alpha=alpha, linewidth=linewidth),
            panel,
        )

    def hline(
        self,
        y: float | str,
        *,
        label: str | None = None,
        color: str | None = None,
        alpha: float | None = None,
        linewidth: float | None = None,
        panel: int = 1,
    ) -> "FigureViewBuilder":
        return self._add(
            axes_action_add_y_axis_window_decorator(lower=y, upper=y, label=label, color=color, alpha=alpha, linewidth=linewidth),
            panel,
        )

    def scatter(
        self,
        *,
        data: str,
        x: str,
        y: str,
        label: str,
        color: str,
        x_data: str | None = None,
        marker: str = "s",
        alpha: float = 1.0,
        size: float = 36.0,
        edge_color: str | None = None,
        edge_width: float = 0.0,
        panel: int = 1,
    ) -> "FigureViewBuilder":
        """Adds a scatter artist from an explicitly named dataset and columns.

        This is useful for view-specific legend entries: place its points
        outside the view limits, and the labelled marker remains in the legend
        without appearing over the plotted data.
        """
        x_table = x_data or data
        payload = _record(
            [
                ("id", _quote(f"{label}-view-marker")),
                ("x", _quote(_column_ref(x_table, x))),
                ("y", _quote(_column_ref(data, y))),
                ("label", _optional_display_text(label)),
                ("colorBy", _optional_text(None)),
                ("sizeBy", _optional_text(None)),
                ("color", _optional_text(color)),
                ("marker", _optional_text(marker)),
                ("alpha", _optional_double(alpha)),
                ("size", _optional_double(size)),
                ("colorbar", _optional_bool(False)),
                ("colorLabel", _optional_display_text(None)),
                ("edgeColor", _optional_text(edge_color)),
                ("edgeWidth", _optional_double(edge_width)),
                ("visibleWhen", _optional_expr("Limelight.TextControlParameterMatch", None)),
            ]
        )
        artist = _constructor("Limelight.PlotArtist.scatter", payload)
        action = AxesAction(_constructor("Limelight.AxesAction.AxesActionAddData", f"({artist})"))
        return self._add(action, panel)

    def vspan(
        self,
        lower: float | str,
        upper: float | str,
        *,
        label: str | None = None,
        color: str | None = None,
        alpha: float | None = None,
        panel: int = 1,
    ) -> "FigureViewBuilder":
        """A band over the panel's full height, between two x values."""
        return self._add(
            axes_action_add_axis_window_decorator(lower=lower, upper=upper, label=label, color=color, alpha=alpha), panel
        )

    def hspan(
        self,
        lower: float | str,
        upper: float | str,
        *,
        label: str | None = None,
        color: str | None = None,
        alpha: float | None = None,
        panel: int = 1,
    ) -> "FigureViewBuilder":
        """A band across the panel's full width, between two y values."""
        return self._add(
            axes_action_add_y_axis_window_decorator(lower=lower, upper=upper, label=label, color=color, alpha=alpha), panel
        )

    def shade(
        self,
        *,
        x: tuple[float | str, float | str],
        y: tuple[float | str, float | str],
        color: str | None = None,
        alpha: float | None = None,
        label: str | None = None,
        panel: int = 1,
    ) -> "FigureViewBuilder":
        return self._add(
            axes_action_add_rect_decorator(x_lower=x[0], x_upper=x[1], y_lower=y[0], y_upper=y[1], label=label, color=color, alpha=alpha),
            panel,
        )

    def annotate(
        self,
        *,
        start: tuple[float, float],
        end: tuple[float, float] | None = None,
        label: str | None = None,
        color: str | None = None,
        label_offset: tuple[float, float] | None = None,
        label_at: str | None = None,
        panel: int = 1,
    ) -> "FigureViewBuilder":
        """An arrow (or, with `end` left unset, a point marker with a label)
        at data coordinates `start`/`end`, as `axes_action_add_annotation`'s
        `PlotArrow` takes them; its label at the start, or halfway along
        with `label_at="middle"`."""

        arrow = PlotArrow(start=start, end=end if end is not None else start)
        return self._add(axes_action_add_annotation(arrow, label=label, color=color, label_offset=label_offset,
                                                    label_at=label_at), panel)

    def shade_regions(
        self,
        regions: Sequence[tuple[float, float, str]],
        *,
        colors: Mapping[str, str],
        y: tuple[float, float],
        x: tuple[float, float] | None = None,
        alpha: float = 0.25,
        panel: int = 1,
    ) -> "FigureViewBuilder":
        """Shades each `(start, end, label)` region `colors.get(label)` gives
        a color for, clipped to `x` (or, left unset, whatever `xlim()` last
        set on this view); a region outside that window, or whose label
        isn't in `colors`, is skipped."""

        x_lower, x_upper = x if x is not None else (self._x_window or (None, None))
        for start, end, label in regions:
            color = colors.get(label)
            if color is None:
                continue
            if x_lower is not None and end < x_lower:
                continue
            if x_upper is not None and start > x_upper:
                continue
            clipped_start = max(start, x_lower) if x_lower is not None else start
            clipped_end = min(end, x_upper) if x_upper is not None else end
            self.shade(x=(clipped_start, clipped_end), y=y, color=color, alpha=alpha, panel=panel)
        return self



def figure_view_builder(figure_id: str, *, id: str | None = None) -> FigureViewBuilder:
    """A `FigureViewBuilder` for `figure_id` - see that class for the chainable
    `.xlim()`/`.shade_regions()`/`.hline()`/... methods it offers."""

    return FigureViewBuilder(figure_id, id=id)


@dataclass(frozen=True)
class PlotArrow:
    start: tuple[float, float]
    end: tuple[float, float]

    def render(self) -> str:
        start_x, start_y = self.start
        end_x, end_y = self.end
        return _record(
            [
                ("start", _record([("x", _dhall_float(start_x)), ("y", _dhall_float(start_y))])),
                ("end", _record([("x", _dhall_float(end_x)), ("y", _dhall_float(end_y))])),
            ]
        )


@dataclass(frozen=True)
class MetadataEntry:
    """One named, typed fact attached to the package. See LimelightProject.add_metadata."""

    name: str
    type: str
    value: str

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("metadata name must not be empty")
        if self.type not in METADATA_TYPES:
            raise ValueError(f"metadata type must be one of {', '.join(METADATA_TYPES)}, got {self.type!r}")
        try:
            parse_metadata_value(self.type, self.value)
        except MetadataError as error:
            raise ValueError(f"metadata {self.name!r}: {error}") from None

    def render(self) -> str:
        return _record(
            [
                ("name", _quote(self.name)),
                ("type", f"Limelight.MetadataType.{self.type}"),
                ("value", _quote(self.value)),
            ]
        )


class Figure:
    """A figure written with the builders - panels, tables, maps, forms - made
    without a project, as a captured figure is.

    `datasets` are what it draws from: datasets shared between build steps
    (an `.ssrec` path, or one read with `read_dataset`), which the figure
    refers to, and datasets of its own (`csv_dataset`, `hdf_dataset`). A
    figure step writes it as a figure package, `fig.write_pfig(path)`; a
    report adds it with `project.add_figure(fig)`, which adds its datasets too.

        summary = read_dataset("_build/data/summary.ssrec")
        fig = Figure(id="summary", title="Summary", table_views=[TableViewSpec(id="t", data=summary.id)],
                     datasets=[summary])
        fig.write_pfig("_build/figures/summary.pfig")

    `Figure.line(...)` is the figure of one panel, said on the call.
    """

    def __init__(
        self,
        *,
        id: str,
        title: str,
        panels: Sequence[Panel] = (),
        caption: str | None = None,
        list_caption: str | None = None,
        size: FigureSize | None = None,
        map_specs: Sequence["MapSpec"] = (),
        table_views: Sequence["TableViewSpec"] = (),
        forms: Sequence[FormSpec] = (),
        datasets: Sequence[Any] = (),
    ) -> None:
        self.spec = FigureSpec(
            id=id,
            title=title,
            panels=list(panels),
            caption=caption,
            list_caption=list_caption,
            size=size,
            map_specs=list(map_specs),
            table_views=list(table_views),
            forms=list(forms),
        )
        self.datasets = list(datasets)
        # A line figure given no x axis takes its kind from the dataset's
        # index, which is known once the figure is added to a project.
        self._infer_x_axis = False

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def title(self) -> str:
        return self.spec.title

    @classmethod
    def line(
        cls,
        *,
        id: str,
        title: str,
        data: Any,
        x: str,
        y: Sequence["str | tuple[str, str] | LineArtist"] = (),
        caption: str | None = None,
        list_caption: str | None = None,
        x_axis: AxisDataType | None = None,
        y_axis: AxisDataType | None = None,
        scatter: Sequence["ScatterArtist"] = (),
        stem: Sequence["StemArtist"] = (),
        time_series: Sequence["TimeSeriesArtist"] = (),
        actions: Sequence["AxesAction"] = (),
        forms: Sequence[FormSpec] = (),
        map_specs: Sequence["MapSpec"] = (),
        table_views: Sequence["TableViewSpec"] = (),
        size: FigureSize | None = None,
        datasets: Sequence[Any] = (),
    ) -> "Figure":
        """A figure of one panel, drawn from one dataset: `data` is its id, or
        the dataset itself (or its `.ssrec` path), which the figure then draws from.

        With no `x_axis`, the dataset's x column says what kind it is: moments
        or dates get a timeSeries axis; anything else (elapsed time included)
        is a number line.
        """
        named = isinstance(data, str) and not data.endswith(".ssrec")  # a dataset's id
        given = [] if named else [as_dataset(data)]
        panel = Panel(
            lines=list(y),
            scatters=list(scatter),
            stems=list(stem),
            time_series=list(time_series),
            actions=list(actions),
            x_axis=x_axis,
            y_axis=y_axis or AxisDataType.continuous(label="Value"),
            data=data if named else given[0].id,
            x=x,
        )
        figure = cls(
            id=id,
            title=title,
            panels=[panel],
            caption=caption,
            list_caption=list_caption,
            size=size,
            map_specs=map_specs,
            table_views=table_views,
            forms=forms,
            datasets=[*given, *datasets],
        )
        figure._infer_x_axis = x_axis is None
        return figure

    def view(self, id: str | None = None) -> "FigureViewBuilder":
        """A view of this figure - `.xlim()`, `.vspan()`, `.shade()`, ... chained -
        for `write_pfig(views=...)` or `project.add_figure_view(...)`."""
        return FigureViewBuilder(self.id, id=id)

    def write_pfig(
        self,
        path: str | Path,
        *,
        views: Sequence["FigureView | FigureViewBuilder"] = (),
        context: "FigureContext | None" = None,
        overwrite: bool = False,
    ) -> Path:
        """Write this figure as a figure package (`.pfig` or `.pfigf`); return `path`.

        The package holds the figure, its views (with none given, one plain
        view with the figure's id), its own datasets, and a reference to
        each shared dataset (`read_dataset`) it draws from, which the report
        must add; and the control parameters the figure brings. Its preview is
        drawn as `LL pdf` draws the figure, in `context`, so it needs the
        `gui` extra.
        """
        from .figure_package import write_figure_package

        return write_figure_package(self, path, context=context, views=views, overwrite=overwrite)


def carried_control_parameters(value: Any) -> list[ControlParameter]:
    """The control parameters `value` (a figure, or any part of one) carries, in
    the order met: those of its `parameter.when(...)` matches and of its
    controls made with `parameter.dropdown()`/`.slider()`."""
    found: dict[str, ControlParameter] = {}

    def walk(item: Any) -> None:
        if isinstance(item, (TextControlParameterMatch, DropdownCtrlSpec, SliderCtrlSpec)):
            if item.parameter is not None:
                found.setdefault(item.parameter.id, item.parameter)
        elif dataclasses.is_dataclass(item) and not isinstance(item, type):
            for item_field in dataclasses.fields(item):
                walk(getattr(item, item_field.name))
        elif isinstance(item, (list, tuple)):
            for element in item:
                walk(element)
        elif isinstance(item, dict):
            for element in item.values():
                walk(element)

    walk(value)
    return list(found.values())


class LimelightProject:
    def __init__(
        self,
        *,
        title: str,
        authors: Sequence[str],
        subtitle: str | None = None,
        description: str | None = None,
        created: str | None = None,
        updated: str | None = None,
        document_version: str | None = None,
        page: PageGeometry | None = None,
        spacing: StorySpacing | None = None,
        typography: Typography | None = None,
        front_matter: FrontMatter | None = None,
    ) -> None:
        self.page = page if page is not None else PageGeometry()
        self.spacing = spacing if spacing is not None else StorySpacing()
        # The typography names fonts by id; the builtin ones it names are
        # declared for it, so a project that says nothing gets a complete
        # `fonts` list, and one that adds its own extends it.
        self.typography = typography if typography is not None else Typography()
        self._fonts: list[Font] = []
        # A labelled code block's tokens by id: (line, start, length, label).
        self._code_tokens: dict[str, list[tuple[int, int, int, str]]] = {}
        for font_id in self.typography.font_ids():
            if font_id in builtin_fonts():
                self.add_builtin_font(font_id)
        self.title = title
        self.authors = list(authors)
        self.subtitle = subtitle
        self.description = description
        self.created = created
        self.updated = updated
        self.document_version = document_version
        self.front_matter = front_matter
        self._control_parameters: list[ControlParameter] = []
        self._metadata: list[MetadataEntry] = []
        # Datasets by id, in the order added.
        self._datasets: dict[str, Dataset] = {}
        self._figures: list[FigureSpec] = []
        # Figure packages added (pfig.OpenedPackage): a zip's held recordings read
        # their files from its scratch folder, which lives as long as it is open.
        self._opened_figure_packages: list[Any] = []
        self._figure_views: list[FigureView] = []
        self._story_markdown: str | None = None
        self._story_base_dir: Path | None = None
        self._story_signers: list[tuple[str, bytes]] = []
        self._image_assets: list[ImageAsset] = []
        self._declared_images: list[_DeclaredImage] = []
        self._resolved_story: ResolvedStory | None = None
        self.image_max_width = DEFAULT_MAX_WIDTH
        self.image_package_prefix = "assets/images"

    # What the project holds, to read: each is added with its `add_*` (or
    # `set_story_markdown`), which checks it.

    @property
    def datasets(self) -> tuple[Dataset, ...]:
        """The datasets, the project's own and those its figures brought."""
        return tuple(self._datasets.values())

    @property
    def figures(self) -> tuple[FigureSpec, ...]:
        return tuple(self._figures)

    @property
    def figure_views(self) -> tuple[FigureView, ...]:
        return tuple(self._figure_views)

    @property
    def control_parameters(self) -> tuple[ControlParameter, ...]:
        return tuple(self._control_parameters)

    @property
    def metadata(self) -> tuple[MetadataEntry, ...]:
        return tuple(self._metadata)

    @property
    def fonts(self) -> tuple[Font, ...]:
        return tuple(self._fonts)

    @property
    def code_tokens(self) -> Mapping[str, list[tuple[int, int, int, str]]]:
        return MappingProxyType(self._code_tokens)

    @property
    def image_assets(self) -> tuple[ImageAsset, ...]:
        return tuple(self._image_assets)

    @property
    def story_markdown(self) -> str | None:
        return self._story_markdown

    def add_control_parameter(self, parameter: ControlParameter) -> ControlParameter:
        """Add a control parameter, made with `ControlParameter.discrete(...)` and the like.

        A figure brings the parameters it uses - in a `visible_when=` match,
        or set by a control made with `parameter.dropdown()`/`.slider()` -
        so this is for one no figure brings. The same parameter added twice
        is added once; a different one under a taken id is refused.
        """
        if not isinstance(parameter, ControlParameter):
            raise TypeError(f"add_control_parameter takes a ControlParameter, not {type(parameter).__name__}")
        existing = next((item for item in self._control_parameters if item.id == parameter.id), None)
        if existing is not None:
            if existing != parameter:
                raise ValueError(
                    f"this project already has a different control parameter {parameter.id!r} "
                    f"({existing.label!r}); declare it once and import it where it is used"
                )
            return existing
        self._control_parameters.append(parameter)
        return parameter

    def add_figure_view(
        self,
        view: "FigureView | FigureViewBuilder | None" = None,
        *,
        id: str | None = None,
        ref: str | None = None,
        actions: Sequence[FigureViewAction | str] = (),
    ) -> FigureView:
        """Add a view of a figure, which the story places as `@figure(id)`.

        Give the view - `fig.view(id=...)`, `figure_view_builder(figure_id,
        id=...)` or a `FigureView` - or its `id`, the figure it shows (`ref`)
        and its `actions`. A figure package brings its own views; this is
        for a view the report adds.
        """

        if view is not None:
            if id is not None or ref is not None or actions:
                raise TypeError("add_figure_view takes a view, or id= and ref=, not both")
            if isinstance(view, FigureViewBuilder):
                id, ref, actions = view.id, view.figure_id, view.actions
            elif isinstance(view, FigureView):
                id, ref, actions = view.id, view.ref, view.actions
            else:
                raise TypeError(f"add_figure_view takes a FigureView or a view builder, not {type(view).__name__}")
        if id is None or ref is None:
            raise TypeError("a figure view needs an id, which the story names, and the figure it shows (ref)")
        if any(existing.id == id for existing in self._figure_views):
            raise ValueError(f"this project already has a figure view {id!r}")
        figure_view = FigureView(
            id=id,
            ref=ref,
            actions=[_figure_view_action_from_value(value) for value in actions],
        )
        self._figure_views.append(figure_view)
        return figure_view

    def set_story_markdown(
        self,
        markdown: str,
        *,
        base_dir: str | Path | None = None,
        signers: Sequence[tuple[str, bytes]] = (),
    ) -> None:
        """Set the story from a string.

        ``base_dir`` is what relative image paths are resolved against, needed
        only when the story has one. A story read from a file gets that for
        free; one built in Python has to say, since the working directory is
        whatever the script was run from.
        """

        self._story_markdown = markdown.strip() + "\n"
        self._story_base_dir = Path(base_dir) if base_dir is not None else None
        self._story_signers = list(signers)
        self._resolved_story = None

    def set_story_markdown_file(
        self,
        path: str | Path,
        *,
        signers: Sequence[tuple[str, bytes]] = (),
    ) -> None:
        """Set the story from a Markdown file on disk.

        This is the form that lets a story be edited in an ordinary Markdown
        editor: image paths in the file are relative to the file, which is what
        every editor's preview assumes.
        """

        source = Path(path)
        self.set_story_markdown(
            source.read_text(encoding="utf-8"),
            base_dir=source.parent,
            signers=signers,
        )

    def add_image(
        self,
        *,
        id: str,
        source_path: str | Path,
        path: str | None = None,
        max_width: int | None = None,
        format: str | None = None,
        quality: int | None = None,
        display_width: ImageWidth | None = None,
        provenance: SourceProvenance | None = None,
        signers: Sequence[tuple[str, bytes]] = (),
    ) -> str:
        """Declare settings for one image and return the reference to write.

        An SVG source becomes a PNG for the reader, drawn through Limelight's
        shared content-addressed cache, and ships itself for PDF export.

        The returned value is the source path as the story should reference it,
        so a generated story can interpolate it directly and go through exactly
        the same discovery pass a hand-written one does.
        """

        declared = _DeclaredImage(
            id=id,
            source_path=Path(source_path),
            path=path,
            max_width=max_width,
            format=format,
            quality=quality,
            display_width=display_width,
            provenance=provenance,
            signers=tuple(signers),
        )
        self._declared_images.append(declared)
        self._resolved_story = None
        return str(source_path)

    def add_builtin_font(self, font_id: str) -> Font:
        """Declare one of the faces Limelight ships: `ubuntu`, `ubuntu-mono`, `noto-sans`, `dejavu-sans`, `dejavu-sans-mono`."""

        builtin = builtin_fonts().get(font_id)
        if builtin is None:
            raise ValueError(f"no builtin font {font_id!r}; there are {', '.join(sorted(builtin_fonts()))}")
        self._require_new_font_id(font_id)
        font = Font(id=font_id, family=builtin.family, source="builtin")
        self._fonts.append(font)
        return font

    def add_system_font(self, font_id: str, family: str) -> Font:
        """Name a font by the family the reader's operating system may have it under.

        It is used where it is installed and skipped where it is not, so it
        goes first in a stack, never last: the last font must be builtin or
        bundled.
        """

        self._require_new_font_id(font_id)
        font = Font(id=font_id, family=family, source="system")
        self._fonts.append(font)
        return font

    def add_bundled_font(
        self,
        font_id: str,
        family: str,
        faces: Sequence[BundledFontFace | tuple[str | Path, int, bool]],
        *,
        licence: str | Path,
    ) -> Font:
        """Carry a font's files in the package, with the licence they are distributed under.

        Each face is a static file at one weight, upright or italic, given as
        a ``BundledFontFace`` or a ``(path, weight, italic)`` tuple; a
        variable font is refused, since the figure renderer cannot select a
        weight from one. ``family`` is the name the files declare, which is
        what the stylesheets look the font up by. Most open licences allow
        bundling and ask for the licence text to travel with the files; a
        font that came with an operating system usually does not, and is
        named with ``add_system_font`` instead.
        """

        self._require_new_font_id(font_id)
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
        font = Font(id=font_id, family=family, source="bundled", faces=resolved_faces, licence_path=licence_path)
        self._fonts.append(font)
        return font

    def add_code_tokens(self, code_id: str, tokens: Iterable[tuple[int, int, int, str]]) -> str:
        """Label a story code block's tokens, for setting it in the document's syntax styles.

        Each token is ``(line, start, length, label)`` over the block's text,
        lines and columns from 0 in Unicode code points, and ``label``
        syntax style names general to particular ("variable
        symbol.velocity"). The story's fence names the tokens by id, after
        the code's language: ```python {tokens=listing}. Returns the id.
        """

        from .story_syntax import CODE_TOKENS_ID, parse_code_tokens

        if not CODE_TOKENS_ID.fullmatch(code_id):
            raise ValueError(f"code tokens id {code_id!r} must be a letter then letters, digits, _ or -")
        if code_id in self._code_tokens:
            raise ValueError(f"code tokens {code_id!r} are already declared")
        rows = [(int(line), int(start), int(length), str(label)) for (line, start, length, label) in tokens]
        parse_code_tokens(code_tokens_json(rows).encode("utf-8"), f"code tokens {code_id!r}")
        self._code_tokens[code_id] = rows
        return code_id

    def _require_new_font_id(self, font_id: str) -> None:
        if any(font.id == font_id for font in self._fonts):
            raise ValueError(f"font {font_id!r} is already declared")

    def add_metadata(
        self,
        name: str,
        value: int | float | str | datetime | date,
        *,
        type: str | None = None,
    ) -> MetadataEntry:
        """Attach a named fact to the package, typed from the value given.

        An int, float or datetime says its own type; a str is a `string`
        unless `type="version"` (or another type) says otherwise, in which
        case the text has to read as that type.
        """
        if isinstance(value, bool):
            raise TypeError("metadata does not have a bool type; write it as a string or an int")
        if type is None:
            if isinstance(value, int):
                type = "int"
            elif isinstance(value, float):
                type = "float"
            elif isinstance(value, (datetime, date)):
                type = "datetime"
            else:
                type = "string"
        text = value.isoformat() if isinstance(value, (datetime, date)) else str(value)
        if any(entry.name == name for entry in self._metadata):
            raise ValueError(f"metadata {name!r} is already declared")
        entry = MetadataEntry(name=name, type=type, value=text)
        self._metadata.append(entry)
        return entry

    def add_dataset(self, dataset: Any) -> Dataset:
        """Add a dataset: one made with `csv_dataset` or `hdf_dataset`, one
        read with `read_dataset`, a seriessource `RecordingSpec`, or the path
        of an `.ssrec`. The package holds it as `datasets/<id>.ssrec`, beside
        its files. Adding the same data under the same id again is a no-op;
        other data under an id already taken is an error."""

        dataset = as_dataset(dataset)
        existing = self._datasets.get(dataset.id)
        if existing is not None:
            if existing is dataset or existing.data_sha256 == dataset.data_sha256:
                return existing
            where = f" ({dataset.path})" if dataset.path is not None else ""
            raise ValueError(f"this project already has other data called {dataset.id!r}{where}; give the new one another id")
        self._datasets[dataset.id] = dataset
        return dataset

    def add_figure(self, figure: Any) -> FigureSpec:
        """Add a figure: one written with the builders (`Figure`, `Figure.line`),
        with the datasets it draws from, or one captured with matplotlib
        (`mpl_subplots`), once `fig.configure(id=..., title=...)` has named it.
        A figure package is added with `add_figure_package`."""

        if isinstance(figure, Figure):
            return self._add_built_figure(figure)
        if hasattr(figure, "_add_to"):
            return figure._add_to(self)
        raise TypeError(f"add_figure takes a Figure or a captured figure, not {type(figure).__name__}")

    def _add_built_figure(self, figure: Figure) -> FigureSpec:
        for dataset in figure.datasets:
            self.add_dataset(dataset)
        spec = figure.spec
        if figure._infer_x_axis:
            [panel] = spec.panels
            x_axis = (
                AxisDataType.time_series(label=panel.x)
                if self._x_is_absolute_time(panel.data)
                else AxisDataType.continuous(label=panel.x)
            )
            spec = replace(spec, panels=[replace(panel, x_axis=x_axis)])
        return self._add_figure_spec(spec)

    def _add_figure_spec(self, figure_spec: FigureSpec) -> FigureSpec:
        if any(existing.id == figure_spec.id for existing in self._figures):
            raise ValueError(f"this project already has a figure {figure_spec.id!r}")
        for parameter in carried_control_parameters(figure_spec):
            self.add_control_parameter(parameter)
        self._figures.append(figure_spec)
        return figure_spec

    def add_figure_package(self, path: str | Path) -> FigureSpec:
        """Add the figure that a figure package (`.pfig` or `.pfigf`, written
        by `CapturingFigure.write_pfig` or `Figure.write_pfig`) holds, with
        its views and datasets.

        Only the package's manifest, spec and `.ssrec`s are read now; the
        data is copied in when the project is written. A dataset the figure
        refers to (one read with `read_dataset`) must be added first. The
        package's preview is not carried into the project.

        Its figure, view and dataset ids must not already be in the project.
        """

        from .figure_package import add_figure_package

        return add_figure_package(self, path)

    def _add_mpl_figure(
        self,
        *,
        id: str,
        title: str,
        panels: Sequence[Any],
        caption: str | None = None,
        list_caption: str | None = None,
        size: FigureSize | None = None,
        dataset_id: str | None = None,
        provenance: "SourceProvenance | None" = None,
        forms: Sequence[FormSpec] = (),
    ) -> FigureSpec:
        """A figure built from `mpl_capture.CapturingAxes` panels: each one
        drew on a real matplotlib Axes with ordinary `scatter`/`plot`/etc
        calls (good for an instant preview) while recording the same calls
        as artists. This registers the panels' plotted arrays (by the column
        names `CapturingAxes` assigned) and turns each panel into the
        matching `Panel` of the real figure - one set of draw calls, no
        second description of the same data.

        The panels must share one `CapturingDataset` (one `subplots()` call
        gives them one). Its columns go into `dataset_id` (`<id>-data` by
        default); columns of another length than the first one captured go
        into a dataset of their own, `<dataset_id>-n<length>`, since a CSV
        dataset's columns are all one length.

        If a dataset of that id is already in this project (typically
        another figure's, captured earlier from the same `CapturingDataset`),
        it is reused, and any column these panels captured since is added to
        it - so two figures sharing a `CapturingDataset` share one dataset
        however their calls interleave.
        """

        dataset_id = dataset_id or f"{id}-data"
        # `id` is this method's own argument here, so the builtin is spelled out.
        datasets = {builtins.id(panel.dataset): panel.dataset for panel in panels}
        if len(datasets) > 1:
            raise ValueError(
                f"figure {id!r}: the panels capture into {len(datasets)} different CapturingDatasets; "
                "build them with one subplots() call, or pass the same dataset= to each"
            )
        captured = next(iter(datasets.values()), None)
        shared = captured.shared if captured is not None else {}
        for dataset in shared.values():
            self._check_shared_added(dataset, f"figure {id!r}")
        groups = captured.partition(dataset_id) if captured is not None else {}
        for group_id, columns in groups.items():
            self._add_or_extend_csv_dataset(group_id, columns, provenance=provenance)
        # Large series: the recordings the panels plot, declared by the
        # script or written by the capture, each added once.
        for dataset in captured.series_datasets(dataset_id) if captured is not None else ():
            self.add_dataset(dataset)
        # A figure that captured no columns of its own - everything it plots
        # is a shared dataset's - has no `<id>-data` to stand in for its panels.
        panel_data = dataset_id if groups or not shared else next(iter(shared))
        return self._add_figure_spec(
            FigureSpec(
                id=id,
                title=title,
                caption=caption,
                list_caption=list_caption,
                size=size,
                panels=[panel.to_panel(data=panel_data, written=dataset_id) for panel in panels],
                forms=list(forms),
            )
        )

    def _check_shared_added(self, dataset: Dataset, what: str) -> None:
        """A shared dataset a figure plots from must be in this project, the same data."""
        added = self._datasets.get(dataset.id)
        if added is None:
            raise ValueError(
                f"{what} plots dataset {dataset.id!r} ({dataset.path}): add it first, "
                f"project.add_dataset({str(dataset.path)!r})"
            )
        if added.data_sha256 != dataset.data_sha256:
            raise ValueError(
                f"{what} was drawn from other data than this project's dataset {dataset.id!r} "
                f"({dataset.path} against {added.path}); one of the two is stale"
            )

    def _add_or_extend_csv_dataset(
        self, dataset_id: str, columns: Mapping[str, Any], *, provenance: "SourceProvenance | None"
    ) -> None:
        existing = self._datasets.get(dataset_id)
        if existing is None:
            self.add_dataset(csv_dataset(id=dataset_id, arrays=columns, provenance=provenance))
            return
        if existing.arrays is None:
            # Not one a capture made: its columns are not this capture's,
            # even where the names (col0, col1, ...) happen to be the same.
            raise ValueError(
                f"dataset {dataset_id!r} is not one a captured figure made, so a captured figure cannot add to it; "
                "give this figure a dataset_id of its own"
            )
        missing = {name: values for name, values in columns.items() if name not in existing.arrays}
        if not missing:
            return
        if existing.spec.signatures:
            raise ValueError(
                f"dataset {dataset_id!r} is signed, so the columns {sorted(missing)} cannot be added to it; "
                "give this figure a dataset_id of its own"
            )
        x = existing.spec.tables[0].x
        if x is not None and x not in existing.arrays:
            raise ValueError(f"dataset {dataset_id!r}'s x is a range, so a captured figure cannot add columns to it; "
                             "give this figure a dataset_id of its own")
        merged = {**existing.arrays, **{name: array(values) for name, values in missing.items()}}
        self._datasets[dataset_id] = csv_dataset(
            id=dataset_id, arrays=merged, title=existing.title, x=x, provenance=existing.spec.provenance
        )

    def _x_is_absolute_time(self, dataset_id: str) -> bool:
        dataset = self._datasets.get(dataset_id)
        return dataset is not None and ss.axis_kind(dataset.spec.tables[0]) in ("utc", "dates")

    def render_project_dhall(self) -> str:
        """project.dhall: datasets are named by their `.ssrec`s, `datasets/<id>.ssrec`."""
        resolved = self.resolve_story()

        project = _record(
            [
                ("title", _quote(self.title)),
                ("subtitle", _optional_display_text(self.subtitle)),
                ("description", _optional_display_text(self.description)),
                ("authors", _list([_quote(author) for author in self.authors], "Text")),
                ("created", _optional_text(self.created)),
                ("updated", _optional_text(self.updated)),
                ("documentVersion", _optional_text(self.document_version)),
                (
                    "frontMatter",
                    "None Limelight.FrontMatter" if self.front_matter is None else f"Some {self.front_matter.render()}",
                ),
            ]
        )
        story = _record(
            [
                ("documentPath", _quote("story/index.md")),
                ("format", "Limelight.StoryFormat.markdown"),
                ("page", self.page.render()),
                ("spacing", self.spacing.render()),
                ("typography", _render_typography(self.typography)),
                ("signatures", _render_signatures(resolved.signatures)),
            ]
        )
        manifest = _record(
            [
                ("limelightVersion", _quote("1.0")),
                ("project", project),
                ("metadata", _list([entry.render() for entry in self._metadata], "Limelight.Metadata")),
                (
                    "controlParameters",
                    _list(
                        [control_parameter.render() for control_parameter in self._control_parameters],
                        "Limelight.ControlParameter",
                    ),
                ),
                ("datasets", _list([_quote(dataset_path(dataset_id)) for dataset_id in self._datasets], "Text")),
                ("figures", _list([figure.render() for figure in self._figures], "Limelight.FigureSpec")),
                ("figureViews", _list([figure_view.render() for figure_view in self._figure_views], "Limelight.FigureView")),
                ("assets", _list([asset.render() for asset in resolved.assets], "Limelight.ImageAsset")),
                ("codeTokens", _list(
                    [_record([("id", _quote(code_id)), ("path", _quote(_code_tokens_path(code_id)))])
                     for code_id in self._code_tokens],
                    "Limelight.CodeTokens",
                )),
                ("fonts", _list([font.render() for font in self._fonts], "Limelight.Font")),
                ("story", story),
            ]
        )
        return "-- Generated by limelight-writer. Edit the Python authoring script instead of this file.\n\n" + "\n".join(
            [
                "let Limelight = ./language-reference/limelight-v1.dhall",
                "",
                "in    " + manifest,
                "    : Limelight.Manifest",
                "",
            ]
        )

    def render_story_markdown(self) -> str:
        """The authored story, or nothing: a package can be figures alone, and
        the app then shows no Story tab rather than a page with a title on it."""

        return self._story_markdown if self._story_markdown is not None else ""

    def resolve_story(self) -> ResolvedStory:
        """Package the story: convert its images, rewrite it, number it, sign it.

        Memoised, because converting images is the expensive part of a build
        and both the manifest and the package folder need the result.
        """

        if self._resolved_story is None:
            self._resolved_story = self._resolve_story()
        return self._resolved_story

    def _resolve_story(self) -> ResolvedStory:
        authored = self.render_story_markdown()
        assets, packaged_paths = self._package_story_images(authored)
        used_asset_paths: dict[str, str] = {}
        for asset in assets:
            for path, _ in asset.file_fingerprints():
                existing_id = used_asset_paths.get(path)
                if existing_id is not None:
                    raise ValueError(f"ImageAsset {asset.id!r} and {existing_id!r} both use package path {path!r}")
                used_asset_paths[path] = asset.id
        markdown = rewrite_image_destinations(authored, packaged_paths.get)

        # Numbering runs on the packaged document, so it sees exactly what a
        # reader will, and images are keyed by the packaged path the rewrite
        # just produced.
        figure_view_numbers: dict[str, int] = {}
        image_numbers: dict[str, int] = {}
        # Tables are numbered in a count of their own.
        table_spec_ids = {spec.id for spec in self._figures if spec.table_views}
        view_refs = {view.id: view.ref for view in self._figure_views if view.id is not None}
        for item in numbered_story_items(markdown, is_table=lambda view_id: view_refs.get(view_id) in table_spec_ids):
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
            _sign_all(markdown.encode("utf-8"), self._story_signers) if self._story_signers else []
        )
        return ResolvedStory(
            markdown=markdown,
            assets=assets,
            signatures=signatures,
        )

    def _package_story_images(self, markdown: str) -> tuple[list[ImageAsset], dict[str, str]]:
        """Convert every image the story references and place it in the package."""

        declared_by_source = {
            declared.source_path.resolve(): declared for declared in self._declared_images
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

            if self._story_base_dir is None and not Path(source).is_absolute():
                raise ImageConversionError(
                    f"Story image {source!r} is a relative path, and the story was set without a base_dir "
                    "to resolve it against: set_story_markdown(..., base_dir=...), or set_story_markdown_file"
                )
            resolved_source = (Path(source) if self._story_base_dir is None else self._story_base_dir / source).resolve()
            declared = declared_by_source.get(resolved_source)
            if declared is not None:
                used_sources.add(resolved_source)

            converted = convert_image(
                resolved_source,
                max_width=_first_set(
                    declared.max_width if declared is not None else None,
                    self.image_max_width,
                ),
                format=declared.format if declared is not None else None,
                quality=declared.quality if declared is not None else None,
            )

            asset_id = declared.id if declared is not None else _image_id_from_source(source)
            if asset_id in used_ids:
                raise ValueError(
                    f"Image id {asset_id!r} is used by more than one image; give one of them an "
                    "explicit id with add_image()"
                )
            used_ids.add(asset_id)

            package_path = (
                declared.path
                if declared is not None and declared.path is not None
                else self._image_package_path(resolved_source, converted)
            )
            assets.append(
                ImageAsset(
                    id=asset_id,
                    source_path=resolved_source,
                    path=package_path,
                    converted=converted,
                    display_width=declared.display_width if declared is not None else None,
                    provenance=declared.provenance if declared is not None else None,
                    signatures=(
                        _sign_all(converted.data, declared.signers)
                        if declared is not None and declared.signers
                        else []
                    ),
                )
            )
            packaged_paths[source] = package_path

        for declared in self._declared_images:
            if declared.source_path.resolve() not in used_sources:
                logger.warning(
                    "add_image(id=%r) declared %s, but the story does not reference it. "
                    "Check the path in the story matches the one declared.",
                    declared.id,
                    declared.source_path,
                )

        return assets, packaged_paths

    def _image_package_path(self, source: Path, converted: ConvertedImage) -> str:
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
        return f"{self.image_package_prefix}/{stem}-{digest}{converted.suffix}"

    def write(self, path: str | Path, *, overwrite: bool = False) -> Path:
        """Write the report; return `path`. Its name says the form:

        - `name.limelight` (or `name.ll`): one zip, always self-contained:
          every dataset's files are copied in;
        - any other name, `name.llf` by convention: a folder, which holds the
          files the writer API wrote and names the files a script named
          (`hdf_dataset(hdf5_path=...)`) where they are; `LL bundle` copies
          them in.

        Each dataset is `datasets/<id>.ssrec` with its files beside it.

        A story that places a figure view the report does not have is
        refused before anything is written.
        """
        target = Path(path)
        if target.name.endswith(_RETIRED_SUFFIXES):
            raise ValueError(
                f"{target}: the .local and dataset package names are retired; a report is a .llf folder, "
                "which may name files outside it, or a .limelight zip"
            )
        if target.name.endswith(ZIP_SUFFIXES):
            return self._write_archive(target, overwrite=overwrite)
        return self._write_folder(target, overwrite=overwrite, bundle=False)

    def _write_folder(self, path: str | Path, *, overwrite: bool, bundle: bool) -> Path:
        """Write the package as a folder; `bundle` copies every file in."""
        package_root = Path(path)
        # Checked before anything is written, so a bad report leaves the last one in place.
        self._check_story_figure_views()
        map_files = self._map_files()
        resolved = self.resolve_story()
        if package_root.exists():
            if not overwrite:
                raise FileExistsError(f"{package_root} already exists")
            if package_root.is_file():
                package_root.unlink()
            else:
                if not package_root.name.endswith(PACKAGE_SUFFIXES):
                    raise ValueError(
                        f"Refusing to recursively overwrite folder {package_root}; "
                        f"a package folder ends in one of {', '.join(PACKAGE_SUFFIXES)}"
                    )
                shutil.rmtree(package_root)

        package_root.mkdir(parents=True, exist_ok=True)
        write_datasets(self._datasets.values(), package_root, bundle=bundle)
        for package_path, source in map_files.items():
            target = package_root / package_path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)

        self._copy_schema(package_root)
        for asset in resolved.assets:
            asset.write_asset_file(package_root)
        for font in self._fonts:
            font.write_files(package_root)
        for code_id, tokens in self._code_tokens.items():
            tokens_path = package_root / _code_tokens_path(code_id)
            tokens_path.parent.mkdir(parents=True, exist_ok=True)
            tokens_path.write_text(code_tokens_json(tokens), encoding="utf-8", newline="\n")
        story_path = package_root / "story" / "index.md"
        story_path.parent.mkdir(parents=True, exist_ok=True)
        story_path.write_text(resolved.markdown, encoding="utf-8", newline="\n")
        manifest = self.render_project_dhall()
        (package_root / "project.dhall").write_text(manifest, encoding="utf-8")
        return package_root

    def _write_archive(self, path: Path, *, overwrite: bool) -> Path:
        """Write the package as one self-contained zip."""
        archive_path = Path(path)
        if archive_path.exists():
            if not overwrite:
                raise FileExistsError(f"{archive_path} already exists")
            archive_path.unlink()

        from .package_io import write_zip

        archive_path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory() as tmp:
            folder = self._write_folder(Path(tmp) / "package", overwrite=True, bundle=True)
            # Sorted, with fixed times: the same project is the same bytes, so
            # a build tool that compares contents sees nothing changed.
            write_zip(
                archive_path,
                {item.relative_to(folder).as_posix(): item for item in folder.rglob("*") if item.is_file()},
            )
        return archive_path

    def _map_files(self) -> dict[str, Path]:
        """The files the maps' layers draw from, by their path in the package."""
        files: dict[str, Path] = {}
        taken: set[str] = set()
        for figure in self._figures:
            for map_spec in figure.map_specs:
                for action in map_spec.actions:
                    for package_path, source in getattr(action, "files", ()):
                        known = files.get(package_path)
                        if package_path in taken or (known is not None and known.resolve() != source.resolve()):
                            raise ValueError(
                                f"figure {figure.id!r}: two files would be written at {package_path!r}; "
                                "give one of them another name"
                            )
                        if not source.is_file():
                            raise FileNotFoundError(f"figure {figure.id!r}: no GeoJSON file at {source}")
                        files[package_path] = source
        return files

    def _check_story_figure_views(self) -> None:
        """Refuse a story that places a figure view the project does not have."""

        problem = unknown_story_figure_views(
            self.render_story_markdown(),
            [view.id for view in self._figure_views if view.id is not None],
            [figure.id for figure in self._figures],
        )
        if problem is not None:
            raise ValueError(f"{problem[0].upper()}{problem[1:]}: add one with add_figure_view(id=..., ref=...)")

    @staticmethod
    def _copy_schema(package_root: Path) -> None:
        source = LANGUAGE_REFERENCE_DIR
        if not source.exists():
            raise FileNotFoundError(f"Cannot find Limelight language reference at {source}")

        target = package_root / "language-reference"
        shutil.copytree(source, target)
