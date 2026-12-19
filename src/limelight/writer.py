from __future__ import annotations

import builtins
import hashlib
import logging
import math
import re
import shutil
import dataclasses
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Iterable, Mapping, Sequence

import pfig
import seriessource as ss

if TYPE_CHECKING:
    from .mpl_capture import CapturingFigure

from .images import (
    DEFAULT_MAX_WIDTH,
    ConvertedImage,
    ImageConversionError,
    convert_image,
)
from .geometry import PageGeometry, StorySpacing
from .datasets import Dataset, HdfColumn, column, as_dataset, csv_dataset, hdf_column, hdf_dataset, read_dataset, save_dataset, write_dataset  # noqa: F401 - the writer API
from .package_io import replacing, write_zip
from .pfig_values import axis_range, ordered, panel_axes_id, plain
from . import manifest
from .manifest import FrontMatter, MetadataEntry
from .errors import LimelightError
from .reader import MANIFEST_NAME, PACKAGE_SUFFIXES, ZIP_SUFFIXES, figure_document_path
from .semantic import check_package
from .signing import DocumentSignature, sign_document
from .story_syntax import code_tokens_json
from .typography import (
    REGULAR,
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
    unparsed_attribute_text,
)

logger = logging.getLogger(__name__)

# Where a package holds its story.
STORY_PATH = "story/index.md"

# Where a package holds its datasets: `datasets/<id>.ssrec`, each beside its files.
DATASETS_FOLDER = "datasets"


def dataset_path(dataset_id: str) -> str:
    """A dataset's `.ssrec` in a package."""
    return f"{DATASETS_FOLDER}/{dataset_id}.ssrec"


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
    column()/pfig.Table, not evaluated by any Limelight runtime transform.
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


def _code_tokens_path(code_id: str) -> str:
    from .story_syntax import CODE_TOKENS_DIR

    return f"{CODE_TOKENS_DIR}/{code_id}.json"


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

    def entry(self) -> manifest.Font:
        """The font as the manifest declares it."""
        if self.source == "bundled":
            source: manifest.FontSource = manifest.BundledSource(
                faces=tuple(
                    manifest.BundledFace(
                        path=self._face_package_path(face),
                        sha256_prefix8=hashlib.sha256(face.source_path.read_bytes()).hexdigest()[:8],
                        weight=face.weight,
                        italic=face.italic,
                    )
                    for face in self.faces
                ),
                licence=self._licence_package_path(),
            )
        elif self.source == "system":
            source = manifest.SystemSource()
        else:
            source = manifest.BuiltinSource()
        return manifest.Font(id=self.id, family=self.family, source=source)


@dataclass(frozen=True)
class SourceProvenance:
    """Where a dataset came from, as its recording's `provenance` says."""

    origin: str | None = None
    release_date: str | None = None
    url: str | None = None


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


# --- control parameters ----------------------------------------------------------


@dataclass(frozen=True)
class TextOption:
    value: str
    label: str


@dataclass(frozen=True)
class ControlParameterDataType:
    """What a control parameter holds: one of its options (`discrete`), or a
    number from `min` to `max` (`integer`, `float`)."""

    kind: str
    default: Any = None
    min: Any = None
    max: Any = None
    options: tuple[TextOption, ...] = ()

    @property
    def effective_default(self) -> Any:
        """The value the parameter starts at: its default, else a discrete one's first option."""
        if self.default is not None:
            return self.default
        return self.options[0].value if self.options else None


@dataclass(frozen=True)
class ControlParameter:
    """A value the reader sets with a control, shared by every figure that uses it.

    Made with `discrete`, `integer` or `float`, and checked as it is made
    (ValueError); `build` gives pfig's model of it, which a figure's document
    lists. What it makes - `when(value)` for an artist's `visible_when=`,
    `dropdown()` and `slider()` for a `pfig.Form`'s controls - carry it, so a
    figure that uses them brings the parameter with it.
    """

    id: str
    label: str
    data_type: ControlParameterDataType

    def __post_init__(self) -> None:
        kind = self.data_type.kind
        if kind == "discrete":
            values = [option.value for option in self.data_type.options]
            if not values:
                raise ValueError(f"Discrete control parameter {self.id!r} must declare at least one option")
            repeated = sorted({value for value in values if values.count(value) > 1})
            if repeated:
                raise ValueError(f"Discrete control parameter {self.id!r} repeats option value {repeated[0]!r}")
            default = self.data_type.default
            if default is not None and default not in values:
                raise ValueError(f"Discrete control parameter {self.id!r} default {default!r} is not an option")
            return
        if kind not in ("integer", "float"):
            raise ValueError(f"ControlParameter {self.id!r} is discrete, integer or float, not {kind!r}")
        default, minimum, maximum = self.data_type.default, self.data_type.min, self.data_type.max
        if None in (default, minimum, maximum):
            raise ValueError(f"ControlParameter {self.id!r} needs a default, a min and a max: a slider steps "
                             "between them")
        if minimum > maximum:
            raise ValueError(f"ControlParameter {self.id!r} min {minimum!r} is greater than max {maximum!r}")
        if not minimum <= default <= maximum:
            raise ValueError(f"ControlParameter {self.id!r} default {default!r} is outside min..max "
                             f"({minimum!r}..{maximum!r})")

    @classmethod
    def discrete(
        cls, *, id: str, label: str, options: Sequence["TextOption | tuple[str, str]"], default: str | None = None
    ) -> "ControlParameter":
        """A dropdown's parameter, made without a project: declare it once, in a
        module the figure scripts and the report both import."""
        normalized = tuple(
            option if isinstance(option, TextOption) else TextOption(value=option[0], label=option[1]) for option in options
        )
        return cls(id=id, label=label, data_type=ControlParameterDataType("discrete", default=default, options=normalized))

    @classmethod
    def integer(cls, *, id: str, label: str, default: int, min: int, max: int) -> "ControlParameter":
        """A slider's parameter: a whole number from `min` to `max`."""
        return cls(id=id, label=label, data_type=ControlParameterDataType("integer", default=default, min=min, max=max))

    @classmethod
    def float(cls, *, id: str, label: str, default: float, min: float, max: float) -> "ControlParameter":
        """A slider's parameter: a number from `min` to `max`."""
        return cls(id=id, label=label, data_type=ControlParameterDataType(
            "float", default=builtins.float(default), min=builtins.float(min), max=builtins.float(max)))

    def build(self) -> pfig.Parameter:
        """The parameter as pfig's model: every field said (a discrete one's
        default, when it gives none, is its first option, as the viewer
        starts it)."""
        data_type = self.data_type
        if data_type.kind == "discrete":
            return pfig.DiscreteParameter(
                id=self.id, label=self.label, default=data_type.effective_default,
                options=[pfig.Option(value=option.value, label=option.label) for option in data_type.options])
        model = pfig.IntegerParameter if data_type.kind == "integer" else pfig.FloatParameter
        return model(id=self.id, label=self.label, default=data_type.default, min=data_type.min, max=data_type.max)

    def dropdown(self, *, label: str | None = None) -> "ParameterDropdown":
        """A dropdown that sets this parameter, for a `pfig.Form`'s controls."""
        return ParameterDropdown(parameter=self, label=label)

    def slider(self, *, label: str | None = None) -> "ParameterSlider":
        """A slider that sets this parameter, for a `pfig.Form`'s controls."""
        return ParameterSlider(parameter=self, label=label)

    def when(self, value: str) -> "ParameterMatch":
        """What an artist's `visible_when=` takes: shown while this parameter is `value`."""
        options = [option.value for option in self.data_type.options]
        if options and value not in options:
            raise ValueError(f"{value!r} is not an option of control parameter {self.id!r}: {', '.join(options)}")
        return ParameterMatch(parameter=self, value=value)


@dataclass(frozen=True)
class ParameterMatch:
    """`parameter.when(value)`: pfig's `VisibleWhen`, carrying the parameter."""

    parameter: ControlParameter
    value: str

    def build(self) -> pfig.VisibleWhen:
        return pfig.VisibleWhen(parameter=self.parameter.id, equals=self.value)


@dataclass(frozen=True)
class ParameterDropdown:
    """`parameter.dropdown()`: pfig's `Dropdown`, carrying the parameter."""

    parameter: ControlParameter
    label: str | None = None

    def build(self) -> pfig.Dropdown:
        return pfig.Dropdown(parameter=self.parameter.id, label=self.label)


@dataclass(frozen=True)
class ParameterSlider:
    """`parameter.slider()`: pfig's `Slider`, carrying the parameter."""

    parameter: ControlParameter
    label: str | None = None

    def build(self) -> pfig.Slider:
        return pfig.Slider(parameter=self.parameter.id, label=self.label)


_CARRIERS = (ParameterMatch, ParameterDropdown, ParameterSlider)


def lowered(value: Any, parameters: dict[str, ControlParameter]) -> Any:
    """`value` - pfig's model, or a list of it - with each `parameter.when()`,
    `.dropdown()` and `.slider()` in it made pfig's own, and the parameters
    they carry put in `parameters`, by id (ValueError for two different
    parameters of one id); a numpy number in it is made Python's, which
    pfig writes."""
    if isinstance(value, _CARRIERS):
        known = parameters.setdefault(value.parameter.id, value.parameter)
        if known.build() != value.parameter.build():
            raise ValueError(f"two different control parameters are both called {value.parameter.id!r}")
        return value.build()
    if isinstance(value, (list, tuple)):
        items = [lowered(item, parameters) for item in value]
        return tuple(items) if any(new is not old for new, old in zip(items, value)) else value
    if type(value).__module__ == "numpy":
        return plain(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type) and hasattr(type(value), "KIND"):
        changes = {}
        for item in dataclasses.fields(value):
            current = getattr(value, item.name)
            new = lowered(current, parameters)
            if new is not current:
                changes[item.name] = new
        return replace(value, **changes) if changes else value
    return value


# --- decorations ---------------------------------------------------------------
#
# What a panel shows besides its artists, as pfig's model: the same helpers
# make a panel's own (`Panel(decorations=[...])`) and a view's (`fig.view(...)
# .vline(...)`). A bound is a number, or an ISO date ("2024-03-01") or
# instant on a time axis.


def vline(x: float | str, *, label: str | None = None, color: str | None = None, alpha: float | None = None,
          line_width: float | None = None) -> pfig.XSpan:
    """A vertical line at `x`."""
    return vspan(x, x, label=label, color=color, alpha=alpha, line_width=line_width)


def hline(y: float | str, *, label: str | None = None, color: str | None = None, alpha: float | None = None,
          line_width: float | None = None) -> pfig.YSpan:
    """A horizontal line at `y`."""
    return hspan(y, y, label=label, color=color, alpha=alpha, line_width=line_width)


def vspan(lower: float | str, upper: float | str, *, label: str | None = None, color: str | None = None,
          alpha: float | None = None, line_width: float | None = None) -> pfig.XSpan:
    """A band over the panel's full height, between two x values (a line when they are equal)."""
    return pfig.XSpan(range=axis_range("x", lower, upper), label=label, color=color, alpha=plain(alpha),
                      line_width=plain(line_width))


def hspan(lower: float | str, upper: float | str, *, label: str | None = None, color: str | None = None,
          alpha: float | None = None, line_width: float | None = None) -> pfig.YSpan:
    """A band across the panel's full width, between two y values (a line when they are equal)."""
    return pfig.YSpan(range=axis_range("y", lower, upper), label=label, color=color, alpha=plain(alpha),
                      line_width=plain(line_width))


def shade(*, x: tuple[float | str, float | str], y: tuple[float | str, float | str], label: str | None = None,
          color: str | None = None, alpha: float | None = None) -> pfig.Rect:
    """A shaded box from `x[0]` to `x[1]` and `y[0]` to `y[1]`, drawn over the
    data without changing the axes' limits."""
    return pfig.Rect(x_range=axis_range("x", *x), y_range=axis_range("y", *y), label=label, color=color,
                     alpha=plain(alpha))


def arrow(start: tuple[float, float], end: tuple[float, float] | None = None, *, label: str | None = None,
          color: str | None = None, label_offset: tuple[float, float] | None = None,
          label_at: str | None = None) -> pfig.Arrow:
    """An arrow from `start` to `end`, in data coordinates; with no `end`, a
    labelled point. Its label is at the start, or halfway along with
    `label_at="middle"`."""

    def point(value: tuple[float, float]) -> tuple[float, float]:
        return (plain(value[0]), plain(value[1]))

    return pfig.Arrow(start=point(start), end=point(end if end is not None else start), label=label, color=color,
                      label_at=label_at, label_offset=None if label_offset is None else point(label_offset))


# --- panels and figures ------------------------------------------------------------


Frame = tuple[float, float, float, float]
"""A panel's exact place in its figure: (left, bottom, width, height), each a
fraction of the figure, as matplotlib's `add_axes` takes them."""

# What a panel draws, in its order: pfig's artists.
Artist = pfig.Line | pfig.Scatter | pfig.Stem | pfig.TimeSeries | pfig.Image


def _with_limits(axis: pfig.Axis, limits: tuple[Any, Any] | None, name: str) -> pfig.Axis:
    if limits is None:
        return axis
    if isinstance(axis, pfig.DiscreteAxis):
        raise ValueError(f"a discrete axis takes no limits: {name}lim= is for a number line or a time axis")
    return replace(axis, limits=ordered(axis_range(name, *limits)))


@dataclass(kw_only=True)
class Panel:
    """One panel of a figure, built into pfig's `Panel`.

    `artists` are pfig's (`pfig.Line`, `pfig.Scatter`, `pfig.Stem`,
    `pfig.TimeSeries`, `pfig.Image`), drawn in the order given, or a line's
    shorthand: a column's name, or a (column, label) pair. `data` and `x`
    are the dataset and the x column for an artist that names neither (its
    `data=None`, its `x=None`), so a panel says them once.

    `x_axis` and `y_axis` are pfig's axes; a panel given no `x_axis` gets
    one from its x column when its figure is added (a time axis for moments
    and days, a number line for anything else), and one given no `y_axis` a
    number line labelled "Value". `xlim` and `ylim` show (lower, upper) on
    an axis, and `decorations` are drawn over the artists (`vline`,
    `vspan`, `shade`, `arrow`, ...).

    Panels without a `frame` are stacked top to bottom in the order they
    are given, each `height` tall relative to the others (all 1 by default);
    a `frame` places the panel exactly instead. Panels whose x axes name no
    `share_group` pan and zoom together; y axes are linked only when they
    name the same `share_group`.
    """

    artists: Sequence["str | tuple[str, str] | Artist"] = ()
    data: str | None = None
    x: str | None = None
    x_axis: pfig.Axis | None = None
    y_axis: pfig.Axis | None = None
    xlim: tuple[Any, Any] | None = None
    ylim: tuple[Any, Any] | None = None
    decorations: Sequence[Any] = ()
    title: str | None = None
    caption: str | None = None
    id: str | None = None
    height: float | None = None
    frame: "Frame | pfig.Frame | None" = None
    # False leaves the panel's legend out; unset, it has one whenever an
    # artist on it is labelled.
    legend: bool | None = None

    def bound_artists(self) -> list[Any]:
        """Its artists as pfig's, each with the panel's `data` and `x` where it names none."""
        artists = []
        for item in self.artists:
            if isinstance(item, tuple):
                item = pfig.Line(data=self.data, y=item[0], label=item[1], x=self.x or None)
            elif isinstance(item, str):
                item = pfig.Line(data=self.data, y=item, label=item, x=self.x or None)
            elif not isinstance(item, (pfig.Line, pfig.Scatter, pfig.Stem, pfig.TimeSeries, pfig.Image)):
                raise TypeError(f"a panel's artist is pfig's Line, Scatter, Stem, TimeSeries or Image (or a line's "
                                f"column name), not {type(item).__name__}")
            changes: dict[str, Any] = {}
            if item.data is None:
                changes["data"] = self.data
            if hasattr(item, "x") and item.x is None and self.x:
                changes["x"] = self.x
            artists.append(replace(item, **changes) if changes else item)
        return artists

    def build(self, panel_id: str, *, x_axis: pfig.Axis | None = None) -> pfig.Panel:
        """The panel as pfig's model, called `panel_id` unless it names its
        own `id`; `x_axis` is the one inferred for it when it gives none."""
        frame = self.frame
        if frame is not None and not isinstance(frame, pfig.Frame):
            left, bottom, width, height = (plain(item) for item in frame)
            frame = pfig.Frame(left=left, bottom=bottom, width=width, height=height)
        x = self.x_axis or x_axis or pfig.ContinuousAxis(label=self.x)
        y = self.y_axis or pfig.ContinuousAxis(label="Value")
        return pfig.Panel(
            id=self.id or panel_id, x=_with_limits(x, self.xlim, "x"), y=_with_limits(y, self.ylim, "y"),
            artists=self.bound_artists(), decorations=list(self.decorations), title=self.title,
            caption=self.caption, legend=self.legend, height=plain(self.height), frame=frame)


def _places_time(spec: ss.RecordingSpec, x: str | None, y: str) -> bool:
    """Whether column `x` of `spec` - for none, the x of the table holding
    `y` - is of moments or days: what a time axis places. False for a column
    there is not, which writing refuses."""
    try:
        if not x:
            return ss.axis_kind(spec.table_of(y)) in ("utc", "dates")
        return spec.column(x).dtype in ("datetime", "date", "calendarPeriod")
    except KeyError:
        return False


def inferred_x_axis(panel: Panel, datasets: Mapping[str, Dataset]) -> pfig.Axis:
    """The x axis of a panel given none, from what its first artist's x
    column places: a time axis for moments and days, a number line for
    anything else (elapsed time included). The column is the artist's x,
    or for none its table's x, in its dataset; a dataset not in `datasets`
    gets a number line, which writing then checks."""
    # An image is placed by its own coordinates, not a column.
    artists = [artist for artist in panel.bound_artists() if not isinstance(artist, pfig.Image)]
    if artists:
        first = artists[0]
        dataset = datasets.get(first.data) if first.data is not None else None
        if dataset is not None and _places_time(dataset.spec, getattr(first, "x", None), first.y):
            return pfig.TimeAxis(label=panel.x)
    return pfig.ContinuousAxis(label=panel.x)


class ViewBuilder:
    """One view of a figure - a zoom, a shaded region, a reference line -
    layered over the figure's own panels; `build` gives pfig's `View`.

    `fig.view("id")` makes one and registers it on its figure, which then
    carries it into a figure package (`fig.write_pfig`) or a report
    (`project.add_figure`); the story places it as `@figure(id)`. A view
    of a figure added from a package is made as `ViewBuilder(figure_id,
    "id")` and added with `project.add_view(view)`.

    Each method adds to the view and returns it, so a view reads as one
    expression:

        fig.view("trace-zoom").xlim(1.5, 2.2).hline(1.0, label="1.0 s", line_width=0.9)

    `panel=` is the panel each acts on: its number, from 1 (the first, by
    default), or its id.
    """

    def __init__(self, figure_id: str, id: str) -> None:
        if not isinstance(id, str) or not id:
            raise TypeError(f"a view has an id, which the story names: view('id'), not {id!r}")
        self.figure_id = figure_id
        self.id = id
        # Each action, with the panel (number or id) it is for.
        self._actions: list[tuple[int | str, str, Any]] = []
        self._x_window: tuple[float, float] | None = None

    def build(self, panel_ids: Sequence[str]) -> pfig.View:
        """The view as pfig's model, its panels named by `panel_ids`, the figure's in order."""

        def panel_id(panel: int | str) -> str:
            if isinstance(panel, str):
                return panel
            if not 1 <= panel <= len(panel_ids):
                raise ValueError(f"view {self.id!r}: figure {self.figure_id!r} has no panel {panel} "
                                 f"(it has {len(panel_ids)})")
            return panel_ids[panel - 1]

        actions = [pfig.SetLimits(panel=panel_id(panel), axis=kind, range=model) if kind in ("x", "y")
                   else pfig.AddDecoration(panel=panel_id(panel), decoration=model)
                   for panel, kind, model in self._actions]
        return pfig.View(id=self.id, actions=actions)

    def _add(self, panel: int | str, kind: str, model: Any) -> "ViewBuilder":
        if isinstance(panel, bool) or not isinstance(panel, (int, str)):
            raise TypeError(f"panel= is a panel's number, from 1, or its id, not {panel!r}")
        self._actions.append((panel, kind, model))
        return self

    def xlim(self, lower: float | str, upper: float | str, *, panel: int | str = 1) -> "ViewBuilder":
        """Show x from `lower` to `upper`: numbers, or ISO dates on a time axis."""
        if not isinstance(lower, str):
            self._x_window = (lower, upper)
        return self._add(panel, "x", ordered(axis_range("x", lower, upper)))

    def ylim(self, lower: float | str, upper: float | str, *, panel: int | str = 1) -> "ViewBuilder":
        """Show y from `lower` to `upper`."""
        return self._add(panel, "y", ordered(axis_range("y", lower, upper)))

    def decorate(self, decoration: Any, *, panel: int | str = 1) -> "ViewBuilder":
        """Draw `decoration` (`vline(...)`, `shade(...)`, or any of pfig's) on the panel."""
        if not isinstance(decoration, (pfig.XSpan, pfig.YSpan, pfig.Rect, pfig.Arrow)):
            raise TypeError(f"a view only sets limits and adds decorations (pfig's XSpan, YSpan, Rect or Arrow), "
                            f"not {type(decoration).__name__}")
        return self._add(panel, "decoration", decoration)

    def vline(self, x: float | str, *, panel: int | str = 1, **style: Any) -> "ViewBuilder":
        return self.decorate(vline(x, **style), panel=panel)

    def hline(self, y: float | str, *, panel: int | str = 1, **style: Any) -> "ViewBuilder":
        return self.decorate(hline(y, **style), panel=panel)

    def vspan(self, lower: float | str, upper: float | str, *, panel: int | str = 1, **style: Any) -> "ViewBuilder":
        return self.decorate(vspan(lower, upper, **style), panel=panel)

    def hspan(self, lower: float | str, upper: float | str, *, panel: int | str = 1, **style: Any) -> "ViewBuilder":
        return self.decorate(hspan(lower, upper, **style), panel=panel)

    def shade(self, *, x: tuple[Any, Any], y: tuple[Any, Any], panel: int | str = 1, **style: Any) -> "ViewBuilder":
        return self.decorate(shade(x=x, y=y, **style), panel=panel)

    def arrow(self, start: tuple[float, float], end: tuple[float, float] | None = None, *, panel: int | str = 1,
              **style: Any) -> "ViewBuilder":
        return self.decorate(arrow(start, end, **style), panel=panel)

    def shade_regions(
        self,
        regions: Sequence[tuple[float, float, str]],
        *,
        colors: Mapping[str, str],
        y: tuple[float, float],
        x: tuple[float, float] | None = None,
        alpha: float = 0.25,
        panel: int | str = 1,
    ) -> "ViewBuilder":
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


def unique_views(views: Iterable[ViewBuilder], figure_id: str) -> None:
    """ValueError for a view of another figure, or two of one id."""
    seen: set[str] = set()
    for view in views:
        if view.figure_id != figure_id:
            raise ValueError(f"view {view.id!r} is of figure {view.figure_id!r}, not of {figure_id!r}")
        if view.id in seen:
            raise ValueError(f"figure {figure_id!r} has two views called {view.id!r}")
        seen.add(view.id)


@dataclass(frozen=True)
class FigureParts:
    """A figure ready to be added to a report or written as a package
    (`Figure.to_figure`, `CapturingFigure.to_figure`): pfig's model of the
    figure, its views and the control parameters it uses; the datasets it
    holds (`datasets`, made by its script) and those it refers to
    (`shared`, read from a file, which a report adds); and the files its
    map draws, by their path in a package."""

    figure: pfig.Figure
    views: tuple[pfig.View, ...] = ()
    parameters: tuple[pfig.Parameter, ...] = ()
    datasets: tuple[Dataset, ...] = ()
    shared: tuple[Dataset, ...] = ()
    files: Mapping[str, bytes] = field(default_factory=dict)


def _map_with_files(figure_id: str, map_: pfig.Map | None, *, read: bool = True) -> tuple[pfig.Map | None, dict[str, bytes]]:
    """The map with each layer's `file`, a `.geojson` file on disk, named as
    a package holds it (`maps/<its name>`), and, with `read`, those files."""
    if map_ is None:
        return None, {}
    files: dict[str, bytes] = {}
    layers = []
    for layer in map_.layers:
        source = Path(layer.file)
        if source.suffix != ".geojson":
            raise ValueError(f"figure {figure_id!r}: a GeoJSON layer's file is a .geojson file, not {source.name!r}")
        path = f"maps/{source.name}"
        if read:
            content = source.read_bytes()
            if files.get(path, content) != content:
                raise ValueError(f"figure {figure_id!r}: two different layers' files are both called {source.name!r}")
            files[path] = content
        layers.append(replace(layer, file=path))
    return replace(map_, layers=layers), files


class Figure:
    """A figure written with pfig's model - panels, a table or a map, and
    forms - made without a project, as a captured figure is.

    `panels` are `Panel`s; `table` a `pfig.Table`; `map` a `pfig.Map`, each
    of whose layers names its `.geojson` file on disk (read when the figure
    is added or written, and held as `maps/<its name>`); `size` a
    `pfig.Size`; `forms` `pfig.Form`s, whose controls are made by
    `parameter.dropdown()` and `.slider()`. A figure is panels, one table or
    one map.

    `datasets` are what it draws from: datasets shared between build steps
    (an `.ssrec` path, or one read with `read_dataset`), which the figure
    refers to, and datasets of its own (`csv_dataset`, `hdf_dataset`). A
    figure step writes it as a figure package, `fig.write_pfig(path)`; a
    report adds it with `project.add_figure(fig)`, which adds its datasets
    and views too.

        summary = read_dataset("_build/data/summary.ssrec")
        fig = Figure(id="summary", title="Summary", table=pfig.Table(data=summary.id), datasets=[summary])
        fig.write_pfig("_build/figures/summary.pfig")

    `Figure.line(...)` is the figure of one panel, said on the call. What
    pfig's format refuses is refused here (ValueError).
    """

    def __init__(
        self,
        *,
        id: str,
        title: str,
        panels: Sequence[Panel] = (),
        table: pfig.Table | None = None,
        map: pfig.Map | None = None,
        caption: str | None = None,
        size: pfig.Size | None = None,
        forms: Sequence[pfig.Form] = (),
        datasets: Sequence[Any] = (),
    ) -> None:
        for panel in panels:
            if not isinstance(panel, Panel):
                raise TypeError(f"figure {id!r}: a panel is a limelight Panel, not {type(panel).__name__}")
        self.id = id
        self.title = title
        self.panels = list(panels)
        self.table = table
        self.map = map
        self.caption = caption
        self.size = size
        self.forms = list(forms)
        self.datasets = [as_dataset(dataset) for dataset in datasets]
        # The views registered with `view(...)`, in order.
        self.views: list[ViewBuilder] = []
        # What the format refuses, refused now, with the x axes as they would be.
        self.build({dataset.id: dataset for dataset in self.datasets}, read=False)

    @classmethod
    def line(
        cls,
        *,
        id: str,
        title: str,
        data: Any,
        x: str,
        artists: Sequence["str | tuple[str, str] | Artist"] = (),
        caption: str | None = None,
        x_axis: pfig.Axis | None = None,
        y_axis: pfig.Axis | None = None,
        xlim: tuple[Any, Any] | None = None,
        ylim: tuple[Any, Any] | None = None,
        decorations: Sequence[Any] = (),
        forms: Sequence[pfig.Form] = (),
        size: pfig.Size | None = None,
        datasets: Sequence[Any] = (),
    ) -> "Figure":
        """A figure of one panel, drawn from one dataset: `data` is its id, or
        the dataset itself (or its `.ssrec` path), which the figure then draws
        from. The rest are the panel's (`Panel`)."""
        named = isinstance(data, str) and not data.endswith(".ssrec")  # a dataset's id
        given = [] if named else [as_dataset(data)]
        panel = Panel(artists=list(artists), data=data if named else given[0].id, x=x, x_axis=x_axis,
                      y_axis=y_axis, xlim=xlim, ylim=ylim, decorations=list(decorations))
        return cls(id=id, title=title, panels=[panel], caption=caption, size=size, forms=forms,
                   datasets=[*given, *datasets])

    def panel_ids(self) -> list[str]:
        """The id of each panel, in order, as the figure carries it: its own,
        or one named after the figure (`<figure>-plot`, `<figure>-plot2`, ...)."""
        return [panel.id or panel_axes_id(self.id, number) for number, panel in enumerate(self.panels, start=1)]

    def view(self, id: str) -> ViewBuilder:
        """A new view of this figure, called `id`, registered on it: `.xlim()`,
        `.vline()`, `.shade()`, ... chained."""
        view = ViewBuilder(self.id, id)
        self.views.append(view)
        unique_views(self.views, self.id)
        return view

    def build(self, datasets: Mapping[str, Dataset], *,
              read: bool = True) -> tuple[pfig.Figure, dict[str, ControlParameter], dict[str, bytes]]:
        """The figure as pfig's model, with each panel's x axis inferred from
        `datasets` where it gives none; the parameters its controls and
        matches carry; and the files its map draws (read when `read`)."""
        parameters: dict[str, ControlParameter] = {}
        map_, map_files = _map_with_files(self.id, self.map, read=read)
        panels = [panel.build(panel_id, x_axis=inferred_x_axis(panel, datasets))
                  for panel, panel_id in zip(self.panels, self.panel_ids())]
        figure = pfig.Figure(id=self.id, title=self.title, caption=self.caption, size=self.size, panels=panels,
                             table=self.table, map=map_, forms=self.forms)
        figure = lowered(figure, parameters)
        try:
            pfig.validate(figure)
        except pfig.Error as error:
            raise ValueError(f"figure {self.id!r}: {error}") from None
        return figure, parameters, map_files

    def to_figure(self, known: Mapping[str, Dataset] = MappingProxyType({})) -> FigureParts:
        """The figure ready to add or write: its x axes inferred from its
        datasets and those `known` (a report's)."""
        datasets = {**known, **{dataset.id: dataset for dataset in self.datasets}}
        figure, parameters, files = self.build(datasets)
        panel_ids = [panel.id for panel in figure.panels]
        return FigureParts(
            figure=figure, views=tuple(view.build(panel_ids) for view in self.views),
            parameters=tuple(parameter.build() for parameter in parameters.values()),
            datasets=tuple(dataset for dataset in self.datasets if dataset.path is None),
            shared=tuple(dataset for dataset in self.datasets if dataset.path is not None), files=files)

    def write_pfig(self, path: str | Path, *, context: "FigureContext | None" = None) -> Path:
        """Write this figure as a figure package (`.pfig` or `.pfigf`),
        replacing what is there; return `path`.

        The package holds the figure, its views (with none, one plain view
        with the figure's id), its own datasets, and a reference to each
        shared dataset (`read_dataset`) it draws from, which the report must
        add; and the control parameters the figure brings. Its preview is
        drawn as `LL pdf` draws the figure, in `context`.
        """
        from .figure_package import write_figure_package

        return write_figure_package(self, path, context=context)


def figure_document(parts: FigureParts, parameters: Mapping[str, pfig.Parameter],
                    datasets: Mapping[str, Dataset], *, held: Iterable[str] = ()) -> pfig.FigurePackage:
    """A figure's document (`pfig.FigurePackage`): the figure with its views
    (one named after it when it has none) and the control parameters it uses
    (from `parameters`, by id), listing the datasets it draws (from
    `datasets`, by id) - those in `held` as held, the rest as referenced.
    LimelightError, naming the figure, for one the format refuses."""
    figure = parts.figure
    views = list(parts.views) or [pfig.View(id=figure.id)]
    panels = {panel.id for panel in figure.panels}
    for view in views:
        for action in view.actions:
            if action.panel not in panels:
                raise LimelightError(f"figure {figure.id!r}: view {view.id!r} names panel {action.panel!r}, which "
                                     "the figure has not")
    used = []
    for parameter_id in used_parameters(figure):
        if parameter_id not in parameters:
            raise LimelightError(f"figure {figure.id!r}: it names control parameter {parameter_id!r}, which there "
                                 "is not")
        used.append(parameters[parameter_id])
    held = set(held)
    entries = []
    for dataset_id in used_datasets(figure):
        dataset = datasets.get(dataset_id)
        if dataset is None:
            raise LimelightError(f"figure {figure.id!r}: it draws dataset {dataset_id!r}, which there is not")
        entries.append((pfig.HeldDataset if dataset_id in held else pfig.ReferencedDataset).of(dataset.spec))
    document = pfig.FigurePackage(figure=figure, views=views, parameters=used, datasets=entries)
    try:
        pfig.dumps(document)
    except pfig.Error as error:
        raise LimelightError(f"figure {figure.id!r}: {error}") from None
    return document


def map_files(figures: Iterable[tuple[str, Mapping[str, bytes]]]) -> dict[str, bytes]:
    """The GeoJSON files figures' map layers draw, by their path in the
    package, from each figure's id and its files."""
    files: dict[str, bytes] = {}
    for figure_id, figure_files in figures:
        for package_path, content in figure_files.items():
            if files.get(package_path, content) != content:
                raise ValueError(
                    f"figure {figure_id!r}: two different files would be written at {package_path!r}; "
                    "give one of them another name"
                )
            files[package_path] = content
    return files


def used_parameters(figure: pfig.Figure) -> list[str]:
    """The ids of the control parameters a figure uses (its artists'
    `visible_when` and its forms' controls), in the order it first names them."""
    used = [artist.visible_when.parameter for panel in figure.panels for artist in panel.artists
            if artist.visible_when is not None]
    used += [control.parameter for form in figure.forms for control in form.controls]
    return list(dict.fromkeys(used))


def used_datasets(figure: pfig.Figure) -> list[str]:
    """The ids of the datasets a figure draws, in the order it first names them."""
    used = [artist.data for panel in figure.panels for artist in panel.artists]
    if figure.table is not None:
        used.append(figure.table.data)
    if figure.map is not None:
        used += [points.data for points in figure.map.points]
    return list(dict.fromkeys(used))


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
        # declared for it when the manifest is made (`fonts`), so it can be
        # set at any time, a project that says nothing gets a complete
        # `fonts` list, and one that adds its own extends it.
        self.typography = typography if typography is not None else Typography()
        # The fonts declared with add_*_font.
        self._fonts: list[Font] = []
        # A labelled code block's tokens by id: (line, start, length, label).
        self._code_tokens: dict[str, list[tuple[int, int, int, str]]] = {}
        self.title = title
        self.authors = list(authors)
        self.subtitle = subtitle
        self.description = description
        self.created = created
        self.updated = updated
        self.document_version = document_version
        self.front_matter = front_matter
        # The control parameters, pfig's model, by id.
        self._control_parameters: dict[str, pfig.Parameter] = {}
        self._metadata: list[MetadataEntry] = []
        # Datasets by id, in the order added.
        self._datasets: dict[str, Dataset] = {}
        # The figures, pfig's model, each built (or read from a figure
        # package) as it is added; with the files each figure's map draws.
        self._figures: list[pfig.Figure] = []
        self._figure_files: dict[str, dict[str, bytes]] = {}
        # The views, pfig's model, each with the id of the figure it is of.
        self._figure_views: list[tuple[str, pfig.View]] = []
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
    def figures(self) -> tuple[pfig.Figure, ...]:
        """The figures, pfig's model, in the order added."""
        return tuple(self._figures)

    @property
    def views(self) -> tuple[pfig.View, ...]:
        """The views of its figures, pfig's model, in the order added."""
        return tuple(view for _, view in self._figure_views)

    @property
    def control_parameters(self) -> tuple[pfig.Parameter, ...]:
        """The control parameters, pfig's model, in the order added."""
        return tuple(self._control_parameters.values())

    @property
    def metadata(self) -> tuple[MetadataEntry, ...]:
        return tuple(self._metadata)

    @property
    def fonts(self) -> tuple[Font, ...]:
        """The fonts the manifest declares: the builtin ones the typography
        names (as it is now), then those added with `add_*_font`."""
        added = {font.id for font in self._fonts}
        named = [Font(id=font_id, family=builtin_fonts()[font_id].family, source="builtin")
                 for font_id in self.typography.font_ids() if font_id in builtin_fonts() and font_id not in added]
        return (*named, *self._fonts)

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
        self._add_parameter(parameter.build())
        return parameter

    def _add_parameter(self, parameter: pfig.Parameter) -> None:
        existing = self._control_parameters.setdefault(parameter.id, parameter)
        if existing != parameter:
            raise ValueError(
                f"this project already has a different control parameter {parameter.id!r} "
                f"({existing.label!r}); declare it once and import it where it is used"
            )

    def add_view(self, view: ViewBuilder) -> pfig.View:
        """Add a view of a figure already added - one from a figure package,
        made as `ViewBuilder(figure_id, "id")` - which the story places as
        `@figure(id)`; return it, pfig's model. A figure's own views
        (`fig.view("id")`) come with it."""
        if not isinstance(view, ViewBuilder):
            raise TypeError(f"add_view takes a ViewBuilder, not {type(view).__name__}")
        figure = next((figure for figure in self._figures if figure.id == view.figure_id), None)
        if figure is None:
            raise ValueError(f"view {view.id!r} is of figure {view.figure_id!r}, which this project has not")
        return self._add_view(figure.id, view.build([panel.id for panel in figure.panels]))

    def _add_view(self, figure_id: str, view: pfig.View) -> pfig.View:
        if any(existing.id == view.id for _, existing in self._figure_views):
            raise ValueError(f"this project already has a view {view.id!r}")
        self._figure_views.append((figure_id, view))
        return view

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
        display_width: "pfig.Millimetres | pfig.Percent | None" = None,
    ) -> str:
        """Declare settings for one image and return the reference to write.

        An SVG source becomes a PNG for the reader, drawn through Limelight's
        shared content-addressed cache, and ships itself for PDF export.

        The returned value is the source path as the story should reference it,
        so a generated story can interpolate it directly and go through exactly
        the same discovery pass a hand-written one does. `display_width`
        is how wide it is drawn: `pfig.Millimetres(value=90)`, or
        `pfig.Percent(value=60)` of the column.
        """

        if display_width is not None and not isinstance(display_width, (pfig.Millimetres, pfig.Percent)):
            raise TypeError(f"display_width is pfig.Millimetres or pfig.Percent, not {type(display_width).__name__}")
        declared = _DeclaredImage(
            id=id,
            source_path=Path(source_path),
            path=path,
            max_width=max_width,
            format=format,
            quality=quality,
            display_width=display_width,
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

    def add_figure(self, figure: "Figure | CapturingFigure") -> pfig.Figure:
        """Add a figure, with its views and the datasets and control
        parameters it brings: one written with the builders (`Figure`,
        `Figure.line`), or one captured with matplotlib (`mpl_subplots`),
        once `fig.configure(id=..., title=...)` has named it; return it as
        the project holds it, pfig's model. A figure package is added with
        `add_figure_package`."""
        from .mpl_capture import CapturingFigure

        if isinstance(figure, Figure):
            parts = figure.to_figure(self._datasets)
        elif isinstance(figure, CapturingFigure):
            parts = figure.to_figure()
        else:
            raise TypeError(f"add_figure takes a Figure or a CapturingFigure, not {type(figure).__name__}")
        return self._add_parts(parts)

    def _add_parts(self, parts: FigureParts) -> pfig.Figure:
        figure = parts.figure
        if any(existing.id == figure.id for existing in self._figures):
            raise ValueError(f"this project already has a figure {figure.id!r}")
        for view in parts.views:
            if any(existing.id == view.id for _, existing in self._figure_views):
                raise ValueError(f"this project already has a view {view.id!r}")
        for parameter in parts.parameters:
            existing = self._control_parameters.get(parameter.id)
            if existing is not None and existing != parameter:
                raise ValueError(f"this project already has a different control parameter {parameter.id!r} "
                                 f"({existing.label!r}); declare it once and import it where it is used")
        for dataset in parts.shared:
            added = self._datasets.get(dataset.id)
            if added is not None and added.data_sha256 != dataset.data_sha256:
                raise ValueError(
                    f"figure {figure.id!r} was drawn from other data than this project's dataset {dataset.id!r} "
                    f"({dataset.path} against {added.path}); one of the two is stale")
        for dataset in (*parts.shared, *parts.datasets):
            self._add_figure_dataset(dataset)
        for parameter in parts.parameters:
            self._add_parameter(parameter)
        self._figures.append(figure)
        self._figure_files[figure.id] = dict(parts.files)
        for view in parts.views:
            self._figure_views.append((figure.id, view))
        return figure

    def _add_figure_dataset(self, dataset: Dataset) -> None:
        """A dataset a figure brings: added, unless it is a later copy of one
        a figure captured from the same `CapturingDataset` brought, with the
        columns captured since, which replaces it."""
        existing = self._datasets.get(dataset.id)
        if existing is not None and existing is not dataset and existing.origin is not None \
                and existing.origin is dataset.origin:
            self._datasets[dataset.id] = dataset
        else:
            self.add_dataset(dataset)

    def add_figure_package(self, path: str | Path) -> pfig.Figure:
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

    def add_document(self, document: pfig.FigurePackage, held: Iterable[Any] = (),
                     files: Mapping[str, bytes] = MappingProxyType({})) -> pfig.Figure:
        """Add a figure's document (`pfig.FigurePackage`, as a figure
        package holds it): its figure, views and parameters, as they are,
        and the datasets it holds (`held`: `Dataset`s or `RecordingSpec`s);
        `files` are those its map draws, by their path in the package. The
        datasets it refers to must have been added, the same data;
        ValueError for what does not fit."""
        figure = document.figure
        if any(existing.id == figure.id for existing in self._figures):
            raise ValueError(f"this project already has a figure {figure.id!r}")
        for view in document.views:
            if any(existing.id == view.id for _, existing in self._figure_views):
                raise ValueError(f"this project already has a view {view.id!r}")
        given = {dataset.id: dataset for dataset in map(as_dataset, held)}
        held = {dataset_id: dataset.spec for dataset_id, dataset in given.items()}
        for dataset in document.datasets:
            if isinstance(dataset, pfig.ReferencedDataset):
                if dataset.id not in self._datasets:
                    raise ValueError(f"the figure {figure.id!r} plots dataset {dataset.id!r}: add it first, with "
                                     "project.add_dataset(...)")
            elif dataset.id in self._datasets:
                raise ValueError(
                    f"this project already has a dataset {dataset.id!r}. Data two figures share is a dataset each "
                    "figure plots from (read_dataset) and the report adds; otherwise give each figure a "
                    "dataset_id of its own")
            elif dataset.id not in held:
                raise ValueError(f"the figure {figure.id!r} holds dataset {dataset.id!r}, which is not given")
        recordings = {**held, **{dataset_id: dataset.spec for dataset_id, dataset in self._datasets.items()
                                 if dataset_id not in held}}
        try:
            pfig.check(document, list(recordings.values()))
        except pfig.Error as error:
            raise ValueError(f"figure {figure.id!r}: {error}") from None
        for parameter in document.parameters:
            existing = self._control_parameters.get(parameter.id)
            if existing is not None and existing != parameter:
                raise ValueError(
                    f"the figure {figure.id!r} uses control parameter {parameter.id!r} ({parameter.label!r}), but "
                    f"this project has a different one under that id ({existing.label!r}); declare it once, in a "
                    "module the figure script and the report both import")
        return self._add_parts(FigureParts(
            figure=figure, views=tuple(document.views), parameters=tuple(document.parameters),
            datasets=tuple(given[dataset.id] for dataset in document.datasets
                           if isinstance(dataset, pfig.HeldDataset)),
            files=files))

    def manifest(self) -> manifest.Manifest:
        """The project's manifest, `project.json`: its datasets named by
        their `.ssrec`s (`datasets/<id>.ssrec`) and its figures by their
        documents (`figures/<id>.json`)."""
        resolved = self.resolve_story()
        return manifest.Manifest(
            title=self.title,
            subtitle=self.subtitle,
            description=self.description,
            authors=tuple(self.authors),
            created=self.created,
            updated=self.updated,
            document_version=self.document_version,
            front_matter=self.front_matter,
            metadata=tuple(self._metadata),
            datasets=tuple(dataset_path(dataset_id) for dataset_id in self._datasets),
            figures=tuple(figure_document_path(figure.id) for figure in self._figures),
            assets=tuple(asset.entry() for asset in resolved.assets),
            code_tokens=tuple(manifest.CodeTokens(id=code_id, path=_code_tokens_path(code_id))
                              for code_id in self._code_tokens),
            fonts=tuple(font.entry() for font in self.fonts),
            story=manifest.Story(
                document_path=STORY_PATH,
                page=self.page,
                spacing=self.spacing,
                typography=self.typography,
                signatures=tuple(resolved.signatures),
            ),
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
        table_spec_ids = {figure.id for figure in self._figures if figure.table is not None}
        view_refs = {view.id: figure_id for figure_id, view in self._figure_views}
        # A figure with no view of its own has one named after it.
        for figure in self._figures:
            if figure.id not in {figure_id for figure_id, _ in self._figure_views}:
                view_refs.setdefault(figure.id, figure.id)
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
                raise LimelightError(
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

        - `name.limelight`: one zip, always self-contained:
          every dataset's files are copied in;
        - `name.llf`: a folder, which holds the files the writer API wrote
          and names the files a script named (`hdf_dataset(hdf5_path=...)`)
          where they are; `LL bundle` copies them in.

        Each dataset is `datasets/<id>.ssrec` with its files beside it. Any
        other name is refused. The package takes `path`'s place only once
        written whole (`package_io.replacing`), so a failure leaves the last
        one in place.

        A project a reader would refuse - a figure that does not fit its
        data, a story that places a figure view the report does not have -
        is refused before anything is written.
        """
        target = Path(path)
        if not target.name.endswith(PACKAGE_SUFFIXES):
            raise ValueError(f"{target}: a report is named {' or '.join(PACKAGE_SUFFIXES)}")
        documents = self.figure_documents()
        self._check(documents)
        as_zip = target.name.endswith(ZIP_SUFFIXES)
        with replacing(target, folder=not as_zip, overwrite=overwrite) as staged:
            if not as_zip:
                self._write_members(staged, documents, bundle=False)
            else:
                with TemporaryDirectory() as tmp:
                    folder = self._write_members(Path(tmp) / "package", documents, bundle=True)
                    # Sorted, with fixed times: the same project is the same bytes, so
                    # a build tool that compares contents sees nothing changed.
                    write_zip(staged, {item.relative_to(folder).as_posix(): item for item in folder.rglob("*") if item.is_file()})
        return target

    def _write_members(self, package_root: Path, documents: Mapping[str, pfig.FigurePackage], *,
                       bundle: bool) -> Path:
        """Write the package's files, with the figures' `documents`, into the
        new folder `package_root`; `bundle` copies every file in."""
        map_files = self._map_files()
        resolved = self.resolve_story()
        package_root.mkdir(parents=True, exist_ok=True)
        write_datasets(self._datasets.values(), package_root, bundle=bundle)
        for package_path, content in map_files.items():
            target = package_root / package_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

        for asset in resolved.assets:
            asset.write_asset_file(package_root)
        for font in self.fonts:
            font.write_files(package_root)
        for code_id, tokens in self._code_tokens.items():
            tokens_path = package_root / _code_tokens_path(code_id)
            tokens_path.parent.mkdir(parents=True, exist_ok=True)
            tokens_path.write_text(code_tokens_json(tokens), encoding="utf-8", newline="\n")
        for figure_id, document in documents.items():
            target = package_root / figure_document_path(figure_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(pfig.dumps(document))
        story_path = package_root / STORY_PATH
        story_path.parent.mkdir(parents=True, exist_ok=True)
        story_path.write_text(resolved.markdown, encoding="utf-8", newline="\n")
        (package_root / MANIFEST_NAME).write_bytes(manifest.dumps(self.manifest()))
        return package_root

    def figure_documents(self) -> dict[str, pfig.FigurePackage]:
        """Each figure's document, by figure id: the figure package
        (`pfig.FigurePackage`) the project holds as `figures/<id>.json`,
        with its views (one named after it when it has none) and the control
        parameters it uses, listing the datasets it draws as referenced (the
        project holds them). LimelightError for one the format refuses, or
        two figures with a view of one id. Checking them against the
        datasets is `write`'s."""
        documents: dict[str, pfig.FigurePackage] = {}
        view_figures: dict[str, str] = {}
        for figure in self._figures:
            views = tuple(view for of, view in self._figure_views if of == figure.id)
            document = figure_document(FigureParts(figure=figure, views=views), self._control_parameters,
                                       self._datasets)
            for view in document.views:
                other = view_figures.setdefault(view.id, figure.id)
                if other != figure.id:
                    raise LimelightError(f"figures {other!r} and {figure.id!r} both have a view {view.id!r}: a "
                                         "figure with no view of its own has one named after it")
            documents[figure.id] = document
        return documents

    def _map_files(self) -> dict[str, bytes]:
        """The files the maps' layers draw from, by their path in the package."""
        return map_files((figure.id, self._figure_files[figure.id]) for figure in self._figures)

    def _check(self, documents: Mapping[str, pfig.FigurePackage]) -> None:
        """Refuse what a reader would (`LimelightPackage.checked`), by the
        same check, `semantic.check_package`: a figure that does not fit its
        data, a story placing a view there is not."""
        datasets = {dataset_id: dataset.spec for dataset_id, dataset in self._datasets.items()}
        check_package(self.manifest(), dict(documents), datasets, self.resolve_story().markdown)
