"""A report: `LimelightProject`, which holds its datasets, figures, views, story and settings, checks them as
they are added, and writes the package (`write`)."""

from __future__ import annotations

import shutil
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Iterable, Mapping, Sequence

import pfig
from pfig.mpl.build import (
    ControlParameter,
    FigureParts,
    ViewBuilder,
    figure_document,
)

from . import manifest
from .assets import BundledFontFace, DeclaredImage, ImageAsset, ResolvedStory, StoryImages, bundled_font, resolve_story
from .builders import Figure, map_files
from .checks import check_package
from .datasets import Dataset, as_dataset, save_dataset
from .errors import LimelightError
from .geometry import PageGeometry, StorySpacing
from .images import DEFAULT_MAX_WIDTH
from .manifest import FrontMatter, MetadataEntry
from .package_io import replacing, write_zip
from .reader import MANIFEST_NAME, PACKAGE_SUFFIXES, ZIP_SUFFIXES, figure_document_path
from .story_syntax import code_tokens_json
from .typography import (
    Typography,
    builtin_fonts,
)

if TYPE_CHECKING:
    from pfig.mpl import CapturingFigure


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


def _code_tokens_path(code_id: str) -> str:
    from .story_syntax import CODE_TOKENS_DIR

    return f"{CODE_TOKENS_DIR}/{code_id}.json"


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
        # The fonts added with `add_*_font`, as the manifest declares them,
        # and the files a bundled one carries, by their path in the package.
        self._fonts: list[manifest.Font] = []
        self._font_files: dict[str, Path] = {}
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
        self._declared_images: list[DeclaredImage] = []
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
    def fonts(self) -> tuple[manifest.Font, ...]:
        """The fonts the manifest declares: the builtin ones the typography
        names (as it is now), then those added with `add_*_font`."""
        added = {font.id for font in self._fonts}
        named = [manifest.Font(id=font_id, family=builtin_fonts()[font_id].family, source=manifest.BuiltinSource())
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

    def add_control_parameter(self, parameter: ControlParameter) -> pfig.Parameter:
        """Add a control parameter, made with `ControlParameter.discrete(...)` and the like.

        A figure brings the parameters it uses - in a `visible_when=` match,
        or set by a control made with `parameter.dropdown()`/`.slider()` -
        so this is for one no figure brings. The same parameter added twice
        is added once; a different one under a taken id is refused.
        """
        if not isinstance(parameter, ControlParameter):
            raise TypeError(f"add_control_parameter takes a ControlParameter, not {type(parameter).__name__}")
        model = parameter.build()
        self._add_parameter(model)
        return self._control_parameters[model.id]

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
        declared = DeclaredImage(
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

    def add_builtin_font(self, font_id: str) -> manifest.Font:
        """Declare one of the faces Limelight ships: `ubuntu`, `ubuntu-mono`, `noto-sans`, `dejavu-sans`, `dejavu-sans-mono`."""

        builtin = builtin_fonts().get(font_id)
        if builtin is None:
            raise ValueError(f"no builtin font {font_id!r}; there are {', '.join(sorted(builtin_fonts()))}")
        self._require_new_font_id(font_id)
        font = manifest.Font(id=font_id, family=builtin.family, source=manifest.BuiltinSource())
        self._fonts.append(font)
        return font

    def add_system_font(self, font_id: str, family: str) -> manifest.Font:
        """Name a font by the family the reader's operating system may have it under.

        It is used where it is installed and skipped where it is not, so it
        goes first in a stack, never last: the last font must be builtin or
        bundled.
        """

        self._require_new_font_id(font_id)
        font = manifest.Font(id=font_id, family=family, source=manifest.SystemSource())
        self._fonts.append(font)
        return font

    def add_bundled_font(
        self,
        font_id: str,
        family: str,
        faces: Sequence[BundledFontFace | tuple[str | Path, int, bool]],
        *,
        licence: str | Path,
    ) -> manifest.Font:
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
        font, files = bundled_font(font_id, family, faces, licence=licence)
        self._fonts.append(font)
        self._font_files.update(files)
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
        `Figure.line`), or one captured with matplotlib (`pfig.mpl.subplots`),
        once `fig.configure(id=..., title=...)` has named it; return it as
        the project holds it, pfig's model. A figure package is added with
        `add_figure_package`."""
        from pfig.mpl import CapturingFigure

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
            fonts=self.fonts,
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
            self._resolved_story = resolve_story(
                self.render_story_markdown(),
                StoryImages(declared=self._declared_images, base_dir=self._story_base_dir,
                            max_width=self.image_max_width, prefix=self.image_package_prefix),
                figures=self._figures, views=self._figure_views, signers=self._story_signers)
        return self._resolved_story

    def write(self, path: str | Path) -> Path:
        """Write the report; return `path`. Its name says the form:

        - `name.limelight`: one zip, always self-contained:
          every dataset's files are copied in;
        - `name.llf`: a folder, which holds the files the writer API wrote
          and names the files a script named (`hdf_dataset(hdf5_path=...)`)
          where they are; `LL bundle` copies them in.

        Each dataset is `datasets/<id>.ssrec` with its files beside it. Any
        other name is refused. The package replaces what is at `path`, and
        takes its place only once written whole (`package_io.replacing`), so
        a failure leaves the last one in place.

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
        with replacing(target, folder=not as_zip) as staged:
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
        for package_path, source in self._font_files.items():
            target = package_root / package_path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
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
            try:
                document = figure_document(FigureParts(figure=figure, views=views), self._control_parameters,
                                           self._datasets)
            except ValueError as error:
                raise LimelightError(str(error)) from None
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
        same check, `checks.check_package`: a figure that does not fit its
        data, a story placing a view there is not."""
        datasets = {dataset_id: dataset.spec for dataset_id, dataset in self._datasets.items()}
        check_package(self.manifest(), dict(documents), datasets, self.resolve_story().markdown)
