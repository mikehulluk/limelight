"""Sample status: a code per sample saying whether it is a value, skipped
(no sample expected; the line joins across it) or absent (expected and not
there, for a declared reason). The fixture is shaped like a logger's
recording - `/values` and `/status`, rows x channels - with one channel read
on every tenth tick only, some bad reads, and a stretch of dropped rows.

The status layer itself (classifying, the pyramid's masks, the marks) is
seriessource's and lightspeed's, and tested there; here is what limelight
does with it: the dataset it writes, verify, the figure, the table and CSV."""

from __future__ import annotations

import csv
import os
from pathlib import Path

import h5py
import matplotlib
import numpy as np
import pytest
import seriessource as ss

matplotlib.use("Agg")

from limelight import Figure, hdf_dataset  # noqa: E402
from limelight.app import LimelightRuntime  # noqa: E402
from limelight.reader import LimelightError, open_limelight  # noqa: E402
from limelight.semantic import validate_manifest_semantics, verify_datasets  # noqa: E402
from limelight import StatusCode  # noqa: E402
from limelight.writer import Index, LimelightProject, Panel, TimeSeriesArtist, hdf_array, AxisDataType  # noqa: E402

N = 20_000
VALID_CODE, BAD_READ, NOT_SCHEDULED, ROW_GAP = 0, 1, 2, 3
CODES = [
    StatusCode(VALID_CODE, "valid", "Valid"),
    StatusCode(BAD_READ, "absent", "Bad read", marker="cross", color="#d62728"),
    StatusCode(NOT_SCHEDULED, "skip", "Not scheduled"),
    StatusCode(ROW_GAP, "absent", "Row gap", marker="none"),
]


def _recording(path: Path) -> Path:
    t = np.arange(N, dtype=np.float64)
    values = np.stack([np.sin(t / 300), np.cos(t / 300), t / N], axis=1)
    status = np.zeros((N, 3), dtype=np.uint8)
    status[[100, 5_000, 5_001], 0] = BAD_READ          # channel 0: three bad reads
    status[200, 1] = BAD_READ                           # channel 1: one
    status[12_000:12_500, :] = ROW_GAP                  # every channel: dropped rows
    status[:, 2] = NOT_SCHEDULED                        # channel 2: read every tenth tick
    status[::10, 2] = VALID_CODE
    status[12_000:12_500, 2] = ROW_GAP
    values[status != VALID_CODE] = np.nan               # as a converter writes them; status decides anyway
    with h5py.File(path, "w") as handle:
        handle["/values"] = values
        handle["/status"] = status
    return path


def _project(h5: Path, codes=CODES, **status_kw) -> LimelightProject:
    project = LimelightProject(title="status", authors=["Test"])
    project.add_dataset(hdf_dataset(
        id="rec",
        hdf5_path=h5,
        index=Index.regular_int(0, 1),
        status_codes=codes,
        y_arrays=[
            hdf_array(f"ch{j}", "/values", column=j, status=status_kw.get("status", "/status"), status_column=j)
            for j in range(3)
        ],
    ))
    return project


# --- the manifest, the writer and verify ------------------------------------


def test_status_round_trips_through_the_dataset(tmp_path: Path) -> None:
    _project(_recording(tmp_path / "rec.h5")).write(tmp_path / "pkg")
    with open_limelight(tmp_path / "pkg") as package:
        manifest = package.manifest_json()
        datasets = package.datasets(manifest)
        validate_manifest_semantics(manifest, datasets)
        assert verify_datasets(datasets) == []
    spec = datasets["rec"]
    assert [(c.code, c.meaning, c.label) for c in spec.status_codes] == [
        (0, "valid", "Valid"), (1, "absent", "Bad read"), (2, "skip", "Not scheduled"), (3, "absent", "Row gap")
    ]
    assert spec.status_codes[3].marker == "none"
    [part] = spec.tables[0].parts
    assert (part.status["ch2"].dataset, part.status["ch2"].column) == ("/status", 2)


def test_a_dataset_without_status_has_none(tmp_path: Path) -> None:
    dataset = hdf_dataset(id="rec", hdf5_path=_recording(tmp_path / "rec.h5"), y_arrays=[hdf_array("ch0", "/values", column=0)])
    [part] = dataset.spec.tables[0].parts
    assert not dataset.spec.status_codes and not part.status


@pytest.mark.parametrize(
    "codes",
    [
        [],
        [*CODES, StatusCode(1, "skip", "Again")],
    ],
)
def test_the_writer_refuses_a_code_table_the_file_or_viewer_cannot_honour(tmp_path: Path, codes) -> None:
    with pytest.raises(LimelightError, match="hdf dataset 'rec'"):
        _project(_recording(tmp_path / "rec.h5"), codes=codes)


def test_a_bad_colour_is_refused_where_the_code_is_made() -> None:
    with pytest.raises(ss.SpecError, match="not-a-colour"):
        StatusCode(9, "absent", "Odd", color="not-a-colour")


def test_a_status_dataset_must_be_integer_and_as_long_as_its_array(tmp_path: Path) -> None:
    h5 = _recording(tmp_path / "rec.h5")
    with h5py.File(h5, "a") as handle:
        handle["/float_status"] = np.zeros((N, 3))
        handle["/short_status"] = np.zeros((10, 3), dtype=np.uint8)
    with pytest.raises(LimelightError, match="different numbers of rows"):
        _project(h5, status="/short_status")
    # seriessource's checked() does not look at an array's type (reported):
    # a float status is refused when it is read, so by verify.
    project = _project(h5, status="/float_status")
    project.write(tmp_path / "pkg")
    with open_limelight(tmp_path / "pkg") as package:
        with pytest.raises(LimelightError, match="integer column cannot be read from"):
            verify_datasets(package.datasets())


def test_verify_fails_on_a_code_the_dataset_does_not_declare(tmp_path: Path) -> None:
    h5 = _recording(tmp_path / "rec.h5")
    _project(h5).write(tmp_path / "pkg")
    with h5py.File(h5, "a") as handle:
        handle["/status"][7, 1] = 42
    with open_limelight(tmp_path / "pkg") as package:
        with pytest.raises(LimelightError, match="dataset 'rec'"):
            verify_datasets(package.datasets())


# --- the app: figures, tables and CSV ----------------------------------------


@pytest.fixture
def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    project = _project(_recording(tmp_path / "rec.h5"))
    project.add_figure(Figure(
        id="both",
        title="Two channels",
        panels=[Panel(
            time_series=[TimeSeriesArtist(data="rec", array="ch0", label="A"), TimeSeriesArtist(data="rec", array="ch1", label="B")],
            data="rec",
            x_axis=AxisDataType.continuous(label="Sample"),
            y_axis=AxisDataType.continuous(label="Value"),
        )],
    ))
    project.write(tmp_path / "pkg")
    package = open_limelight(tmp_path / "pkg")
    runtime = LimelightRuntime(package, package.manifest_json())
    yield runtime
    runtime.close()


def test_a_panel_names_each_kind_of_absence_once(runtime) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from matplotlib.figure import Figure

    from limelight.qt_app import _render_figure_view_to_matplotlib_figure

    figure = Figure(figsize=(6, 3))
    _render_figure_view_to_matplotlib_figure(runtime, figure, "both")
    [axes] = [a for a in figure.axes if a.get_legend() is not None]
    labels = [text.get_text() for text in axes.get_legend().get_texts()]
    # Both channels have bad reads, named once; row gaps are never marked.
    # (A time series' own label is not a legend entry, with or without status.)
    assert labels == ["Bad read"]


def test_a_table_shows_why_a_cell_is_empty(runtime) -> None:
    preview = runtime.table_preview("rec", None, limit=110)
    by_name = dict(zip(preview.columns, zip(*preview.rows)))
    assert by_name["ch0"][100] == "Bad read"
    assert by_name["ch2"][1] == "" and by_name["ch2"][10] != ""


def test_a_csv_export_leaves_skipped_and_absent_cells_empty(runtime, tmp_path: Path) -> None:
    out = tmp_path / "rec.csv"
    runtime.export_table_csv("rec", "ch0", str(out))
    rows = list(csv.reader(out.open()))
    assert rows[0] == ["ch0"] and rows[101] == [""] and rows[1] != [""]
    assert all(row == [""] for row in rows[12_001:12_501])
