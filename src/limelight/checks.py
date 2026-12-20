"""The checks of a project as a whole: what writing it, `LL verify` and
opening it all refuse (`check_package`).

A project's figures are pfig's documents (`figures/<id>.json`, read by
`LimelightPackage.figures`): their rules are the `.pfig` format's, and each
is `pfig.check`ed against the project's datasets here, with what holds
across figures (one view of each id, one parameter of each id). The story
is checked against the figures' views and the declared assets. What the
manifest alone says (metadata, assets, the story's settings, fonts) is
checked when it is read (`manifest.check`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pfig
import seriessource as ss

from .errors import LimelightError
from .story_markdown import story_image_references, unknown_story_figure_views

if TYPE_CHECKING:
    from .manifest import Manifest


def check_package(manifest: "Manifest", figures: dict[str, pfig.FigurePackage], datasets: dict[str, Any],
                  story: str) -> None:
    """A project whole: its `figures` against its `datasets`
    (`check_figures`) and its `story`, the Markdown, against both
    (`check_story`). The one check of a project: `LimelightProject.write`
    runs it before writing, and `LimelightPackage.checked` on opening (so
    `LL verify`, `LL pdf` and the app). LimelightError if it fails."""
    check_figures(figures, datasets)
    check_story(story, manifest, figures)


def check_story(story: str, manifest: "Manifest", figures: dict[str, pfig.FigurePackage]) -> None:
    """The story's Markdown against what the package holds: each
    `@figure(...)` names a view of one of the `figures` (a figure with no
    views of its own has one named after it), and each image is an asset
    the `manifest` declares. LimelightError if not."""
    where = f"Story document {manifest.story.document_path!r}"
    views = [view.id for package in figures.values() for view in package.views]
    problem = unknown_story_figure_views(story, views, figures)
    if problem is not None:
        raise LimelightError(f"{where}: {problem}")
    declared = {asset.path for asset in manifest.assets}
    for reference in story_image_references(story):
        if reference.src not in declared:
            raise LimelightError(f"{where} references image {reference.src!r}, which is not a declared asset")


def verify_datasets(datasets: dict[str, Any]) -> list[str]:
    """`verify`'s reading of every dataset: `spec.verify()`, which reads each
    block and checks it, and every value as reading does (types, categories,
    status codes, the order of times). A dataset reading a `url` file not
    downloaded is not read: returned, a line each, for UNCHECKED."""
    unchecked = []
    for dataset_id, spec in datasets.items():
        missing = [url for url in spec.urls() if not url.downloaded()]
        if missing:
            unchecked.extend(f"{dataset_id}: {url.url} is not downloaded" for url in missing)
            continue
        try:
            spec.verify()
        except ss.Error as error:
            raise LimelightError(f"dataset {dataset_id!r}: {error}") from error
    return unchecked


def check_figures(figures: dict[str, pfig.FigurePackage], datasets: dict[str, Any]) -> None:
    """Each of the `figures` (as `LimelightPackage.figures()` reads them)
    against the `datasets` (seriessource `RecordingSpec`s by id, as
    `LimelightPackage.datasets()` loads them), by pfig's rules; across
    figures, one view of each id (the story names a view by it) and one
    parameter of each id (every figure that uses it shares its value)."""
    views: dict[str, str] = {}
    parameters: dict[str, tuple[str, pfig.Parameter]] = {}
    for figure_id, package in figures.items():
        try:
            pfig.check(package, list(datasets.values()))
        except pfig.Error as error:
            raise LimelightError(f"figure {figure_id!r}: {error}") from None
        for view in package.views:
            if view.id in views:
                raise LimelightError(f"figures {views[view.id]!r} and {figure_id!r} both have a view {view.id!r}")
            views[view.id] = figure_id
        for parameter in package.parameters:
            found = parameters.setdefault(parameter.id, (figure_id, parameter))
            if found[1] != parameter:
                raise LimelightError(f"figures {found[0]!r} and {figure_id!r} use different control parameters "
                                     f"called {parameter.id!r}; a parameter is one value every figure using it "
                                     "shares")
