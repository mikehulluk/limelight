"""A project's manifest, `project.json` (doc/design/project-format.md): the
model, as plain frozen dataclasses, and its codec.

The manifest says what a project is: its title and authors, its metadata,
the datasets (`.ssrec`s) and figures (pfig documents) it holds, the story's
images and code tokens, its fonts, and the story's page, spacing,
typography and signatures. It is read once, into `Manifest`, and every
renderer reads that.

Its rules are pfig's and seriessource's: camelCase fields, a `kind` on an
object that is one of several kinds, closed objects (an unknown field is
refused), an optional field left out (never `null`), strict text
(`ss.read_json`) and a version header, `"limelight": 1`. A field whose type
admits `None` is optional and absent when `None`; every other field is
required, and always written.

- `loads(data)` reads the bytes of a `project.json`, checks every rule that
  needs nothing outside the manifest (`check`), and returns the `Manifest`;
  a `ManifestError` names the place of the first broken rule as a JSON path
  (`story.typography.body.weight`).
- `dumps(manifest)` checks the same rules, then writes the bytes: keys
  sorted, two-space indent, UTF-8 as it is, a final newline. The same
  manifest is always the same bytes.
"""

from __future__ import annotations

import dataclasses
import functools
import json
import math
import re
import types
import typing
from dataclasses import dataclass
from typing import Any, ClassVar, Literal, Union

import pfig
import seriessource as ss

from .geometry import PageGeometry, StorySpacing
from .metadata import METADATA_TYPES, MetadataError, parse_metadata_value
from .reader import MANIFEST_NAME, LimelightError
from .signing import ALGORITHM, DocumentSignature
from .typography import (
    GUARANTEED_SOURCES,
    MATHS_FONTS,
    MAX_WEIGHT,
    MIN_WEIGHT,
    SYNTAX_COLOUR,
    SYNTAX_NAME,
    Typography,
    builtin_font_by_family,
    builtin_fonts,
)

FORMAT_VERSION = 1
VERSION_FIELD = "limelight"
KIND = "project"
# The JSON integers every reader holds exactly.
MAX_INTEGER = 2**53 - 1


class ManifestError(LimelightError):
    """The manifest breaks a rule of the format. `path` is the place in it,
    as a JSON path (`story.typography.body.weight`), or "" for the whole."""

    def __init__(self, path: str, text: str) -> None:
        self.path = path
        self.text = text
        super().__init__(f"{path}: {text}" if path else text)


# --- the model ------------------------------------------------------------------------


@dataclass(frozen=True)
class FrontMatter:
    """The pages before the story, in the viewer and the PDF: a cover made
    from the title, subtitle and authors, a table of contents and a table of
    figures, each shown if asked for. `cover_label` is a line above the
    title, set in capitals, and `cover_date` one below the authors."""

    cover_page: bool = False
    table_of_contents: bool = False
    table_of_figures: bool = False
    cover_label: str | None = None
    cover_date: str | None = None


MetadataType = Literal["int", "float", "datetime", "string", "version"]


@dataclass(frozen=True)
class MetadataEntry:
    """One named, typed fact attached to the package (`add_metadata`). The
    value is text, read as `type` says; a value that is not one is refused
    (ValueError) when the entry is made."""

    name: str
    type: MetadataType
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


@dataclass(frozen=True)
class ImageAsset:
    """One bundled story image: `path` in the package, in `format` (the
    reader-safe encoding); `display_width` how wide to draw it when the
    story does not say (pfig's widths); `svg_path` the SVG it was drawn
    from, which the PDF places, for an image from one."""

    id: str
    path: str
    format: Literal["png", "jpeg"]
    display_width: pfig.Millimetres | pfig.Percent | None = None
    svg_path: str | None = None


@dataclass(frozen=True)
class CodeTokens:
    """A labelled code block's tokens, in a JSON file of their own at `path`
    (story/code/<id>.json), which the story's fence names by `id`."""

    id: str
    path: str


@dataclass(frozen=True)
class BuiltinSource:
    """A face Limelight ships, named by the font's family."""

    KIND: ClassVar[str] = "builtin"


@dataclass(frozen=True)
class SystemSource:
    """Whatever the reader's system has under the font's family."""

    KIND: ClassVar[str] = "system"


@dataclass(frozen=True)
class BundledFace:
    """One static file of a bundled font: `path` in the package, the first
    eight hex digits of its SHA-256, its CSS weight and slant."""

    path: str
    sha256_prefix8: str
    weight: int
    italic: bool


@dataclass(frozen=True)
class BundledSource:
    """Files the package carries, with the licence they came under."""

    KIND: ClassVar[str] = "bundled"
    faces: tuple[BundledFace, ...]
    licence: str


FontSource = Union[BuiltinSource, SystemSource, BundledSource]


@dataclass(frozen=True)
class Font:
    """A font the document's text can be set in, named by `id` in a text
    style's stack; `family` is the face's name as its files declare it."""

    id: str
    family: str
    source: FontSource


@dataclass(frozen=True)
class Story:
    """The story: its Markdown document in the package, the page it is laid
    out on, its spacing and typography, and the signatures over the
    document's bytes."""

    document_path: str
    page: PageGeometry
    spacing: StorySpacing
    typography: Typography
    signatures: tuple[DocumentSignature, ...] = ()


@dataclass(frozen=True)
class Manifest:
    """A project's `project.json`. `datasets` are the paths of its
    `.ssrec`s (`datasets/<id>.ssrec`) and `figures` of its figure documents
    (`figures/<id>.json`), in the package."""

    KIND: ClassVar[str] = KIND
    title: str
    authors: tuple[str, ...]
    story: Story
    subtitle: str | None = None
    description: str | None = None
    created: str | None = None
    updated: str | None = None
    document_version: str | None = None
    front_matter: FrontMatter | None = None
    metadata: tuple[MetadataEntry, ...] = ()
    datasets: tuple[str, ...] = ()
    figures: tuple[str, ...] = ()
    assets: tuple[ImageAsset, ...] = ()
    code_tokens: tuple[CodeTokens, ...] = ()
    fonts: tuple[Font, ...] = ()


# --- the schema, from the annotations -------------------------------------------------


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


# Where a field's JSON name is not its Python name in camelCase.
_JSON_NAMES = {
    (DocumentSignature, "public_key_b64"): "publicKey",
    (DocumentSignature, "signature_b64"): "signature",
}


@dataclass(frozen=True)
class _Field:
    name: str
    json: str
    hint: Any
    required: bool


def _is_union(hint: Any) -> bool:
    return typing.get_origin(hint) in (Union, types.UnionType)


def _members(hint: Any) -> tuple[Any, ...]:
    return typing.get_args(hint) if _is_union(hint) else (hint,)


@functools.cache
def _fields(cls: type) -> tuple[_Field, ...]:
    hints = typing.get_type_hints(cls)
    found = []
    for item in dataclasses.fields(cls):
        hint = hints[item.name]
        optional = type(None) in _members(hint)
        if optional:
            rest = tuple(member for member in _members(hint) if member is not type(None))
            hint = rest[0] if len(rest) == 1 else Union[rest]  # noqa: UP007
        found.append(_Field(item.name, _JSON_NAMES.get((cls, item.name), _camel(item.name)), hint, not optional))
    return tuple(found)


def _join(path: str, name: str) -> str:
    return f"{path}.{name}" if path else name


# --- reading --------------------------------------------------------------------------


def loads(data: bytes | str) -> Manifest:
    """The manifest `data` (a `project.json`) holds, every rule checked
    (`check`); ManifestError naming the place of the first that fails."""
    try:
        document = ss.read_json(data, MANIFEST_NAME)
    except ss.JsonError as error:
        raise ManifestError(error.place, error.reason if error.place else str(error)) from None
    if not isinstance(document, dict) or VERSION_FIELD not in document:
        raise ManifestError("", f"not a Limelight project's manifest: it has no {VERSION_FIELD!r}")
    version = document[VERSION_FIELD]
    if type(version) is not int or version != FORMAT_VERSION:
        raise ManifestError(VERSION_FIELD, f"format version {version!r}, made by another version of Limelight; "
                                           f"this one reads version {FORMAT_VERSION} only: rebuild the package")
    manifest = _object(Manifest, document, "", skip={VERSION_FIELD})
    check(manifest)
    return manifest


def _value(hint: Any, value: Any, path: str) -> Any:
    members = _members(hint)
    if all(dataclasses.is_dataclass(member) for member in members):
        if not isinstance(value, dict):
            raise ManifestError(path, f"must be an object, not {_json_type(value)}")
        if len(members) == 1 and getattr(members[0], "KIND", None) is None:
            return _object(members[0], value, path)
        kinds = {member.KIND: member for member in members}
        kind = value.get("kind")
        if kind is None:
            raise ManifestError(path, f"must be an object of kind {' or '.join(map(repr, kinds))}: it has no 'kind'")
        if kind not in kinds:
            raise ManifestError(_join(path, "kind"), f"{kind!r} is not one of {', '.join(map(repr, kinds))}")
        return _object(kinds[kind], value, path)
    origin = typing.get_origin(hint)
    if origin is tuple:
        if not isinstance(value, list):
            raise ManifestError(path, f"must be a list, not {_json_type(value)}")
        item_hint = typing.get_args(hint)[0]
        return tuple(_value(item_hint, item, f"{path}[{index}]") for index, item in enumerate(value))
    if origin is Literal:
        allowed = typing.get_args(hint)
        if value not in allowed or not isinstance(value, str):
            raise ManifestError(path, f"{value!r} is not one of {', '.join(map(repr, allowed))}")
        return value
    if hint is bool:
        if not isinstance(value, bool):
            raise ManifestError(path, f"must be true or false, not {_json_type(value)}")
        return value
    if hint is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ManifestError(path, f"must be an integer, not {_json_type(value)}")
        return value
    if hint is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ManifestError(path, f"must be a number, not {_json_type(value)}")
        return float(value)
    if hint is str:
        if not isinstance(value, str):
            raise ManifestError(path, f"must be text, not {_json_type(value)}")
        return value
    raise TypeError(f"the manifest has no reading of {hint!r}")  # pragma: no cover - a bug in the model


def _object(cls: type, obj: dict[str, Any], path: str, skip: set[str] | frozenset[str] = frozenset()) -> Any:
    known = {item.json: item for item in _fields(cls)}
    kind = getattr(cls, "KIND", None)
    if kind is not None and obj.get("kind") != kind:
        raise ManifestError(_join(path, "kind"), f"must be {kind!r}")
    for key in obj:
        if key in skip or (key == "kind" and kind is not None):
            continue
        if key not in known:
            what = f"a {kind!r}" if kind is not None else f"this object ({cls.__name__})"
            raise ManifestError(_join(path, key), f"is not a field of {what}")
    for item in known.values():
        if item.required and item.json not in obj:
            raise ManifestError(_join(path, item.json), "is missing: it is required")
    arguments = {item.name: _value(item.hint, obj[item.json], _join(path, item.json))
                 for item in known.values() if item.json in obj}
    arguments.update({item.name: None for item in known.values() if item.json not in obj})
    try:
        return cls(**arguments)
    except ValueError as error:
        raise ManifestError(path, str(error)) from None


def _json_type(value: Any) -> str:
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, (int, float)):
        return f"the number {value!r}"
    if isinstance(value, str):
        return f"the text {value!r}"
    if isinstance(value, list):
        return "a list"
    return "an object"


# --- writing --------------------------------------------------------------------------


def dumps(manifest: Manifest) -> bytes:
    """`manifest` as the bytes of its `project.json`, every rule checked
    first (ManifestError, naming the place)."""
    if not isinstance(manifest, Manifest):
        raise TypeError(f"dumps takes a Manifest, not {type(manifest).__name__}")
    check(manifest)
    document = _json(manifest, Manifest)
    document[VERSION_FIELD] = FORMAT_VERSION
    text = json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
    return (text + "\n").encode("utf-8")


def _json(value: Any, hint: Any) -> Any:
    if dataclasses.is_dataclass(value):
        kind = getattr(type(value), "KIND", None)
        obj: dict[str, Any] = {} if kind is None else {"kind": kind}
        for item in _fields(type(value)):
            field_value = getattr(value, item.name)
            if field_value is not None:
                obj[item.json] = _json(field_value, item.hint)
        return obj
    if isinstance(value, (tuple, list)):
        item_hint = typing.get_args(hint)[0] if typing.get_origin(hint) is tuple else Any
        return [_json(item, item_hint) for item in value]
    if hint is float or isinstance(value, float):
        number = float(value)
        # A whole number as JSON writes one, `15`, not `15.0`.
        return int(number) if number.is_integer() and abs(number) < 2**53 else number
    return value


# --- the rules ------------------------------------------------------------------------


def check(manifest: Manifest) -> None:
    """Every rule that needs nothing outside the manifest: each value's type
    and range, ids once each, paths inside the package, fonts and the
    typography that names them. ManifestError for the first broken."""
    if not isinstance(manifest, Manifest):
        raise ManifestError("", f"a manifest is a limelight.manifest.Manifest, not {type(manifest).__name__}")
    _check_types(manifest, Manifest, "")
    _Rules(manifest).check()


def _check_types(value: Any, hint: Any, path: str) -> None:
    """Each value is of its field's type: what reading guarantees, for a
    manifest made in Python."""
    members = _members(hint)
    if all(dataclasses.is_dataclass(member) for member in members):
        if not isinstance(value, members):
            names = " or ".join(member.__name__ for member in members)
            raise ManifestError(path, f"must be a {names}, not {type(value).__name__}")
        for item in _fields(type(value)):
            field_value = getattr(value, item.name)
            if field_value is None:
                if item.required:
                    raise ManifestError(_join(path, item.json), "is missing: it is required")
                continue
            _check_types(field_value, item.hint, _join(path, item.json))
        return
    origin = typing.get_origin(hint)
    if origin is tuple:
        if not isinstance(value, (tuple, list)):
            raise ManifestError(path, f"must be a list, not {type(value).__name__}")
        for index, item in enumerate(value):
            _check_types(item, typing.get_args(hint)[0], f"{path}[{index}]")
        return
    if origin is Literal:
        if value not in typing.get_args(hint):
            raise ManifestError(path, f"{value!r} is not one of {', '.join(map(repr, typing.get_args(hint)))}")
        return
    if hint is bool:
        ok = isinstance(value, bool)
    elif hint is int:
        ok = isinstance(value, int) and not isinstance(value, bool) and abs(value) <= MAX_INTEGER
    elif hint is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    else:
        ok = isinstance(value, hint)
    if not ok:
        raise ManifestError(path, f"{value!r} is not a {getattr(hint, '__name__', hint)}"
                                  + (" (a finite number)" if hint is float else ""))


def _positive(value: float, path: str) -> None:
    if value <= 0:
        raise ManifestError(path, f"{value!r} must be greater than 0")


def _weight(value: int, path: str) -> None:
    if not MIN_WEIGHT <= value <= MAX_WEIGHT:
        raise ManifestError(path, f"{value!r} is not a weight between {MIN_WEIGHT} and {MAX_WEIGHT}")


def _package_path(path: str, where: str) -> None:
    """A path in a manifest names a file inside the package."""
    if not path:
        raise ManifestError(where, "must not be empty")
    if path.startswith("/") or "\\" in path:
        raise ManifestError(where, f"{path!r} must be a relative POSIX path")
    parts = path.split("/")
    if any(part in {"", "."} for part in parts):
        raise ManifestError(where, f"{path!r} contains an empty or current-directory segment")
    if ".." in parts:
        raise ManifestError(where, f"{path!r} must not escape the package root")


class _Rules:
    def __init__(self, manifest: Manifest) -> None:
        self.manifest = manifest

    def check(self) -> None:
        self._metadata()
        self._paths()
        self._story()
        self._fonts()

    def _metadata(self) -> None:
        seen: set[str] = set()
        for index, entry in enumerate(self.manifest.metadata):
            path = f"metadata[{index}]"
            if not entry.name.strip():
                raise ManifestError(_join(path, "name"), "must not be empty")
            if entry.name in seen:
                raise ManifestError(_join(path, "name"), f"metadata {entry.name!r} is declared more than once")
            seen.add(entry.name)
            try:
                parse_metadata_value(entry.type, entry.value)
            except MetadataError as error:
                raise ManifestError(_join(path, "value"), f"metadata {entry.name!r}: {error}") from None

    def _paths(self) -> None:
        """Every file the manifest names is inside the package, and named once."""
        claimed: dict[str, str] = {}

        def claim(path: str, where: str) -> None:
            _package_path(path, where)
            if path in claimed:
                raise ManifestError(where, f"{path!r} is also {claimed[path]}")
            claimed[path] = where

        for index, path in enumerate(self.manifest.datasets):
            claim(path, f"datasets[{index}]")
        for index, path in enumerate(self.manifest.figures):
            claim(path, f"figures[{index}]")
        ids: set[str] = set()
        for index, asset in enumerate(self.manifest.assets):
            where = f"assets[{index}]"
            if asset.id in ids:
                raise ManifestError(_join(where, "id"), f"image {asset.id!r} is declared more than once")
            ids.add(asset.id)
            claim(asset.path, _join(where, "path"))
            width = asset.display_width
            if width is not None:
                _positive(width.value, _join(where, "displayWidth.value"))
                if isinstance(width, pfig.Percent) and width.value > 100:
                    raise ManifestError(_join(where, "displayWidth.value"), f"{width.value!r} must be at most 100")
            if asset.svg_path is not None:
                if not asset.svg_path.lower().endswith(".svg"):
                    raise ManifestError(_join(where, "svgPath"), f"{asset.svg_path!r} is not an .svg file")
                claim(asset.svg_path, _join(where, "svgPath"))
        ids = set()
        for index, tokens in enumerate(self.manifest.code_tokens):
            where = f"codeTokens[{index}]"
            if tokens.id in ids:
                raise ManifestError(_join(where, "id"), f"code tokens {tokens.id!r} are declared more than once")
            ids.add(tokens.id)
            claim(tokens.path, _join(where, "path"))
        claim(self.manifest.story.document_path, "story.documentPath")

    def _story(self) -> None:
        story = self.manifest.story
        for name in ("width_mm", "height_mm"):
            value = getattr(story.page, name)
            if value is not None:
                _positive(value, f"story.page.{_camel(name)}")
        typography = story.typography
        _positive(typography.line_height, "story.typography.lineHeight")
        _positive(typography.maths_scale, "story.typography.mathsScale")
        if typography.maths_font not in MATHS_FONTS:
            raise ManifestError("story.typography.mathsFont",
                                f"{typography.maths_font!r} is not one of {', '.join(MATHS_FONTS)}")
        for name, style in typography.styles().items():
            where = f"story.typography.{name}"
            if not style.fonts:
                raise ManifestError(_join(where, "fonts"), "names no fonts")
            _positive(style.size_pt, _join(where, "sizePt"))
            _weight(style.weight, _join(where, "weight"))
        names: set[str] = set()
        for index, style in enumerate(typography.syntax):
            where = f"story.typography.syntax[{index}]"
            if not SYNTAX_NAME.fullmatch(style.name):
                raise ManifestError(_join(where, "name"),
                                    f"{style.name!r} is not a syntax style name (dotted words, eg variable.readonly)")
            if style.name in names:
                raise ManifestError(_join(where, "name"), f"syntax style {style.name!r} is given twice")
            names.add(style.name)
            if style.colour is not None and not SYNTAX_COLOUR.fullmatch(style.colour):
                raise ManifestError(_join(where, "colour"), f"{style.colour!r} is not #rrggbb")
            if style.weight is not None:
                _weight(style.weight, _join(where, "weight"))
        for index, signature in enumerate(story.signatures):
            if signature.algorithm != ALGORITHM:
                raise ManifestError(f"story.signatures[{index}].algorithm",
                                    f"{signature.algorithm!r} is not {ALGORITHM!r}")

    def _fonts(self) -> None:
        kinds: dict[str, str] = {}
        for index, font in enumerate(self.manifest.fonts):
            where = f"fonts[{index}]"
            if font.id in kinds:
                raise ManifestError(_join(where, "id"), f"font {font.id!r} is declared twice")
            kinds[font.id] = font.source.KIND
            if isinstance(font.source, BuiltinSource) and builtin_font_by_family(font.family) is None:
                known = ", ".join(sorted(entry.family for entry in builtin_fonts().values()))
                raise ManifestError(_join(where, "family"), f"no builtin font is called {font.family!r}; there are "
                                                            f"{known}")
            if isinstance(font.source, BundledSource):
                if not font.source.faces:
                    raise ManifestError(_join(where, "source.faces"), f"font {font.id!r} bundles no faces")
                _package_path(font.source.licence, _join(where, "source.licence"))
                for face_index, face in enumerate(font.source.faces):
                    face_where = _join(where, f"source.faces[{face_index}]")
                    _package_path(face.path, _join(face_where, "path"))
                    _weight(face.weight, _join(face_where, "weight"))
                    if re.fullmatch(r"[0-9a-f]{8}", face.sha256_prefix8) is None:
                        raise ManifestError(_join(face_where, "sha256Prefix8"),
                                            f"{face.sha256_prefix8!r} is not eight lowercase hex digits")
        for name, style in self.manifest.story.typography.styles().items():
            where = f"story.typography.{name}.fonts"
            for font_id in style.fonts:
                if font_id not in kinds:
                    raise ManifestError(where, f"names unknown font {font_id!r}")
            last = style.fonts[-1]
            if kinds[last] not in GUARANTEED_SOURCES:
                raise ManifestError(where, f"ends its font stack with {last!r}, a system font; the last font must be "
                                           "builtin or bundled, so the stack always has a face")


__all__ = [
    "FORMAT_VERSION", "KIND", "MANIFEST_NAME", "VERSION_FIELD",
    "BuiltinSource", "BundledFace", "BundledSource", "CodeTokens", "Font", "FontSource", "FrontMatter",
    "ImageAsset", "Manifest", "ManifestError", "MetadataEntry", "MetadataType", "Story", "SystemSource",
    "check", "dumps", "loads",
]
