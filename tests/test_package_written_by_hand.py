"""A package written without limelight's writer: the recordings by
seriessource, the figure's document by figo and `project.json` from
limelight's model of it (`limelight.manifest`). It is the one package that
does not follow `LimelightProject` when the format moves, so the format is
checked end to end on its own: what is written by hand opens and checks.
(example00 writes the same report with the writer.)"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import figo
import seriessource as ss

from limelight import manifest
from limelight.datasets import load_spec
from limelight.geometry import PageGeometry, StorySpacing
from limelight.reader import open_limelight
from limelight.typography import Typography

# The data, each dataset a seriessource recording: a CSV, and its spec beside
# it as an .ssrec, which the manifest names.
MEASUREMENTS = {
    "day": ["2026-08-01", "2026-08-01", "2026-08-02", "2026-08-02", "2026-08-03", "2026-08-03", "2026-08-04"],
    "voltage": [4.18, 4.16, 4.10, 4.08, 4.01, 3.98, 3.92],
    "temperature": [21.4, 21.7, 22.0, 22.2, 22.5, 22.8, 23.1],
}

DAILY_SUMMARY = {
    "day": ["2026-08-01", "2026-08-02", "2026-08-03", "2026-08-04"],
    "mean-voltage": [4.17, 4.09, 3.995, 3.92],
    "mean-temperature": [21.55, 22.10, 22.65, 23.10],
}

# The figure, with its one view and the parameter its form sets: figo's
# model, written as the figure's document. Its datasets are the project's,
# referred to by id (`figure_document`).
COLLECTION_PERIOD = figo.TimeRange(start="2026-08-01T00:00:00Z", end="2026-08-04T00:00:00Z")
FIGURE = figo.Figure(
    id="voltage-over-time",
    title="Mean voltage over time",
    caption="Daily averaging removes individual sensor jitter while preserving the discharge trend.",
    # Drawn at two thirds of the column, a little squarer than the default;
    # the size a figure is drawn at is the figure's to say.
    size=figo.Size(width=figo.Percent(value=66), aspect=0.7),
    panels=[
        figo.Panel(
            id="voltage-plot",
            x=figo.TimeAxis(label="Day", share_group="time", calendar="day"),
            y=figo.ContinuousAxis(label="Mean voltage", unit="V"),
            artists=[figo.Line(data="daily-summary", y="mean-voltage", label="Mean voltage")],
        )
    ],
    forms=[figo.Form(controls=[figo.Dropdown(parameter="sensor-site")])],
)
VIEWS = [
    figo.View(id="figure-view-0", actions=[
        figo.SetLimits(panel="voltage-plot", axis="x", range=COLLECTION_PERIOD),
        figo.AddDecoration(panel="voltage-plot",
                           decoration=figo.XSpan(range=COLLECTION_PERIOD, label="Collection period")),
    ])
]
PARAMETERS = [
    figo.DiscreteParameter(
        id="sensor-site",
        label="Sensor site",
        options=[figo.Option(value="workbench", label="Workbench"),
                 figo.Option(value="window-sill", label="Window sill")],
        default="workbench",
    )
]

STORY_MARKDOWN = """# Overview

Measurements were collected once per minute over seven days.

@figure(figure-view-0)

# Daily data

The table below is the bundled daily aggregate used by the figure.
"""

# The project's manifest, `project.json`: the model it is read into
# (limelight.manifest), made here and written by `manifest.dumps`. Every
# field is said; the page, spacing and typography are the defaults but for
# narrower side margins.
MANIFEST = manifest.Manifest(
    title="Battery discharge check",
    subtitle="Seven day Arduino logger sample",
    description="A small Limelight project showing raw voltage readings, a daily aggregate, and a guided story.",
    authors=("Limelight examples",),
    created="2026-08-05",
    document_version="0.1",
    metadata=(
        manifest.MetadataEntry(name="publishdate", type="datetime", value="2026-08-08T09:30:00+01:00"),
        manifest.MetadataEntry(name="campaign", type="string", value="bench-discharge-2026"),
        manifest.MetadataEntry(name="sensor-count", type="int", value="4"),
        manifest.MetadataEntry(name="pipeline", type="version", value="1.4.0"),
    ),
    # Each dataset is a seriessource recording, its spec an .ssrec beside its
    # CSV, and each figure a figure package's document (figo's spec.json),
    # both written by this script.
    datasets=("datasets/raw-measurements.ssrec", "datasets/daily-summary.ssrec"),
    figures=(f"figures/{FIGURE.id}.json",),
    # The faces the text names. `builtin` fonts ship with Limelight, so a
    # reader has them whatever their machine has installed; the stacks fall
    # back from Ubuntu to Noto Sans where a glyph is missing.
    fonts=tuple(
        manifest.Font(id=font_id, family=family, source=manifest.BuiltinSource())
        for font_id, family in (("ubuntu", "Ubuntu"), ("noto-sans", "Noto Sans"), ("ubuntu-mono", "Ubuntu Mono"),
                                ("dejavu-sans-mono", "DejaVu Sans Mono"))
    ),
    story=manifest.Story(
        document_path="story/index.md",
        page=PageGeometry(margin_lr_mm=10.0),
        spacing=StorySpacing(),
        typography=Typography(),
    ),
)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_recording(path: Path, *, id: str, title: str, x: str | None, columns: list[ss.Column],
                    values: dict[str, list[object]], provenance: dict[str, str] | None = None) -> None:
    """One dataset: its CSV, and the .ssrec that reads it, beside it."""
    with ss.RecordingWriter(path, id=id, title=title, provenance=provenance) as out:
        out.table(id, columns=columns, x=x)
        out.write(id, {
            name: np.array(column, dtype="datetime64[D]") if name == "day" else np.array(column, dtype=float)
            for name, column in values.items()
        })


def figure_document(package: Path) -> bytes:
    """The figure's document, referring to the dataset it draws, which the package holds."""
    spec = load_spec(package / "datasets" / "daily-summary.ssrec", confine="checked", what="daily-summary")
    return figo.dumps(figo.FigurePackage(figure=FIGURE, views=VIEWS, parameters=PARAMETERS,
                                         datasets=[figo.ReferencedDataset.of(spec)]))


def write_package(output: Path) -> Path:
    if output.exists():
        if output.is_file():
            output.unlink()
        elif output.suffix in (".llf", ".limelight"):
            shutil.rmtree(output)
        else:
            raise ValueError(f"Refusing to overwrite a folder that is not a package: {output}")

    output.mkdir(parents=True, exist_ok=True)
    datasets = output / "datasets"
    datasets.mkdir()
    write_recording(
        datasets / "raw-measurements.csv",
        id="raw-measurements",
        title="Raw measurements",
        x=None,
        columns=[
            ss.Column("day", "date", label="Day", description="Collection day"),
            ss.Column("voltage", "double", label="Voltage", unit="V", description="Measured battery voltage"),
            ss.Column("temperature", "double", label="Temperature", unit="C",
                      description="Ambient temperature near the logger"),
        ],
        values=MEASUREMENTS,
        provenance={"origin": "Synthetic sensor readings generated for this example.", "releaseDate": "2026-08-05"},
    )
    write_recording(
        datasets / "daily-summary.csv",
        id="daily-summary",
        title="Daily summary",
        # One row per day from 2026-08-01: the days are what the figure's
        # calendar axis draws against.
        x="day",
        columns=[
            ss.Column("day", "date", label="Day", description="Collection day"),
            ss.Column("mean-voltage", "double", label="Mean voltage", unit="V", description="Daily mean voltage"),
            ss.Column("mean-temperature", "double", label="Mean temperature", unit="C",
                      description="Daily mean temperature"),
        ],
        values=DAILY_SUMMARY,
    )
    (output / "figures").mkdir()
    (output / "figures" / f"{FIGURE.id}.json").write_bytes(figure_document(output))
    write_text(output / "story" / "index.md", STORY_MARKDOWN)

    (output / "project.json").write_bytes(manifest.dumps(MANIFEST))
    return output


def test_a_package_written_by_hand_opens_and_checks(tmp_path: Path) -> None:
    folder = write_package(tmp_path / "report.llf")
    with open_limelight(folder) as package:
        read, _ = package.checked()
        assert read == MANIFEST
        assert sorted(package.figures()) == [FIGURE.id]
        assert sorted(package.datasets()) == ["daily-summary", "raw-measurements"]
