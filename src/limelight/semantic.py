"""`verify`'s checks of a project's figures against its datasets.

A project's figures are pfig's documents (`figures/<id>.json`, read by
`LimelightPackage.figures`): their rules are the `.pfig` format's, and each
is `pfig.check`ed against the project's datasets here, with what holds
across figures (one view of each id, one parameter of each id). What the
manifest alone says (metadata, assets, the story, fonts) is checked when it
is read (`manifest.check`).
"""

from __future__ import annotations

from typing import Any

import pfig
import seriessource as ss

from .reader import LimelightError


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
            pfig.check(package, datasets)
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
