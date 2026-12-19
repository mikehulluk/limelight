"""Image artists (pfig-format.md, 8.3): captured from `imshow` and
`pcolormesh`, built with `ImageArtist` or `ax.image`, carried through a
figure package, and drawn by the one renderer the viewer and the PDF share."""

from __future__ import annotations

import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import numpy as np
import pfig
import pytest
import seriessource as ss
from matplotlib import pyplot
from matplotlib.collections import QuadMesh
from matplotlib.colors import LogNorm
from matplotlib.figure import Figure as MplFigure
from matplotlib.image import AxesImage

from limelight import Figure, LimelightProject, mpl_subplots, read_dataset
from limelight.app import LimelightRuntime
from limelight.mpl_capture import MplCaptureWarning
from limelight.reader import LimelightError, open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import AxisDataType, ImageArtist, Panel
from conftest import view_of


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    yield
    pyplot.close("all")


def _captured(fig):
    project = LimelightProject(title="T", authors=["Test"])
    spec = project.add_figure(fig.configure(id="fig", title="Fig"))
    return spec, project


def _image_reader_of(project: LimelightProject, artist: ImageArtist):
    recording = next(dataset for dataset in project.datasets if dataset.id == artist.data).spec
    opened = recording.open()
    return opened, opened.images[artist.image]


def _recording(tmp_path: Path, values: np.ndarray, **axes) -> Path:
    path = tmp_path / "camera.ssrec"
    with ss.RecordingWriter(tmp_path / "camera.h5", id="camera") as out:
        out.image("frame", values, unit="counts", label="Brightness", **axes)
    out.spec.save(path)
    return path


def _render(project: LimelightProject, tmp_path: Path, figure_id: str) -> MplFigure:
    from limelight.figure_render import render_figure_view

    folder = project.write(tmp_path / "report.llf")
    with open_limelight(folder) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets(), package.figures())
        figure = MplFigure()
        render_figure_view(LimelightRuntime(package, manifest), figure, figure_id)
    return figure


# --- capture -------------------------------------------------------------------


def test_imshow_is_an_image_placed_by_its_extent():
    fig, ax = mpl_subplots()
    values = np.arange(12.0).reshape(3, 4)
    image = ax.imshow(values, cmap="magma", vmin=0.0, vmax=20.0, interpolation="nearest", alpha=0.5,
                      extent=(0.0, 8.0, 0.0, 3.0), aspect="auto")
    fig.colorbar(image, label="Counts")
    spec, project = _captured(fig)

    [panel] = spec.panels
    [artist] = panel.artists
    assert (artist.colormap, artist.vmin, artist.vmax, artist.interpolation, artist.alpha, artist.aspect) == (
        "magma", 0.0, 20.0, "nearest", 0.5, "auto")
    assert (artist.colorbar, artist.color_label) == (True, "Counts")
    # An extent with bottom < top keeps y the right way up; row 0 (origin "upper") is at the top.
    assert panel.y_axis.inverted is None
    opened, reader = _image_reader_of(project, artist)
    with opened:
        np.testing.assert_array_equal(reader.read(), values)
        np.testing.assert_allclose(reader.column_axis.centres(), [1.0, 3.0, 5.0, 7.0])
        np.testing.assert_allclose(reader.row_axis.centres(), [2.5, 1.5, 0.5])


def test_imshow_by_default_is_upside_down_over_row_numbers():
    fig, ax = mpl_subplots()
    ax.imshow(np.zeros((2, 3)))
    spec, project = _captured(fig)
    [panel] = spec.panels
    [artist] = panel.artists
    assert panel.y_axis.inverted is True
    assert (artist.colormap, artist.aspect, artist.colorbar) == ("viridis", "equal", False)
    opened, reader = _image_reader_of(project, artist)
    with opened:
        np.testing.assert_allclose(reader.row_axis.centres(), [0.0, 1.0])


def test_a_log_norm_is_a_log_scale_with_its_lower_end():
    fig, ax = mpl_subplots()
    ax.imshow(np.array([[1.0, 10.0], [100.0, 1000.0]]), norm=LogNorm())
    spec, _ = _captured(fig)
    [artist] = spec.panels[0].artists
    assert (artist.scale, artist.vmin, artist.vmax) == ("log", 1.0, 1000.0)


def test_pcolormesh_stores_its_edges_on_a_time_x_axis():
    fig, ax = mpl_subplots()
    times = np.arange("2024-01-01T00:00", "2024-01-01T00:11", dtype="datetime64[m]")
    frequencies = np.array([0.0, 10.0, 20.0, 40.0])
    ax.pcolormesh(times, frequencies, np.arange(30.0).reshape(3, 10), cmap="inferno")
    spec, project = _captured(fig)
    [panel] = spec.panels
    [artist] = panel.artists
    assert panel.x_axis.kind == "timeSeries"
    assert (artist.colormap, artist.colorbar) == ("inferno", False)
    opened, reader = _image_reader_of(project, artist)
    with opened:
        np.testing.assert_array_equal(reader.row_axis.edges(), frequencies)
        assert reader.column_axis.dtype == "datetime"
        assert reader.column_axis.edges()[0] == np.datetime64("2024-01-01T00:00", "ns")


def test_pcolormesh_takes_centres_and_a_grid_of_them():
    fig, ax = mpl_subplots()
    x, y = np.meshgrid(np.array([0.0, 1.0, 3.0]), np.array([5.0, 6.0]))
    ax.pcolormesh(x, y, np.ones((2, 3)), shading="nearest")
    spec, project = _captured(fig)
    [artist] = spec.panels[0].artists
    opened, reader = _image_reader_of(project, artist)
    with opened:
        np.testing.assert_array_equal(reader.column_axis.centres(), [0.0, 1.0, 3.0])
        np.testing.assert_array_equal(reader.row_axis.centres(), [5.0, 6.0])


def test_a_mesh_that_is_not_a_grid_stays_in_the_preview():
    fig, ax = mpl_subplots()
    x, y = np.meshgrid(np.arange(4.0), np.arange(3.0))
    with pytest.warns(MplCaptureWarning, match="2-D mesh"):
        ax.pcolormesh(x + y * 0.1, y, np.ones((2, 3)))
    assert ax._images == []


def test_rgb_and_contours_stay_in_the_preview():
    fig, ax = mpl_subplots()
    with pytest.warns(MplCaptureWarning, match="RGB"):
        ax.imshow(np.zeros((2, 2, 3)))
    with pytest.warns(MplCaptureWarning, match="contour"):
        ax.contour(np.random.default_rng(0).random((5, 5)))
    with pytest.warns(MplCaptureWarning, match="contourf"):
        ax.contourf(np.random.default_rng(0).random((5, 5)))
    assert ax._images == []


def test_a_colormap_the_format_does_not_have_is_refused():
    fig, ax = mpl_subplots()
    with pytest.raises(ValueError, match="colormap 'jet' is not one a figure package draws"):
        ax.imshow(np.zeros((2, 2)), cmap="jet")
    with pytest.raises(ValueError, match="colormap 'turbo'"):
        ax.pcolormesh(np.zeros((2, 2)), cmap="turbo")
    assert ax._images == []


# --- built, rendered, and through a figure package ------------------------------


def test_a_built_image_is_drawn_upright_with_its_colour_bar(tmp_path: Path):
    path = _recording(tmp_path, np.arange(12.0).reshape(3, 4), row_axis=ss.ImageAxis(centres=ss.Range(0.0, 1.0)))
    project = LimelightProject(title="T", authors=["Test"])
    project.add_dataset(read_dataset(path))
    project.add_figure(Figure(id="cam", title="Camera", panels=[Panel(
        artists=[ImageArtist(data="camera", image="frame", colormap="gray", missing_color="red")],
        x_axis=AxisDataType.continuous(), y_axis=AxisDataType.continuous(inverted=True),
    )]))
    figure = _render(project, tmp_path, "cam")
    axes, colorbar = figure.axes
    [image] = [child for child in axes.get_children() if isinstance(child, AxesImage)]
    assert image.get_cmap().name == "gray"
    assert axes.yaxis_inverted()
    assert axes.get_xlim() == (-0.5, 3.5)
    assert colorbar.get_ylabel() == "Brightness (counts)"


def test_uneven_cells_are_drawn_cell_by_cell(tmp_path: Path):
    path = _recording(tmp_path, np.ones((2, 3)), column_axis=ss.ImageAxis(edges=np.array([0.0, 1.0, 3.0, 7.0])))
    project = LimelightProject(title="T", authors=["Test"])
    project.add_dataset(read_dataset(path))
    project.add_figure(Figure(id="cam", title="Camera", panels=[Panel(
        artists=[ImageArtist(data="camera", image="frame", colorbar=False)],
    )]))
    figure = _render(project, tmp_path, "cam")
    [axes] = figure.axes
    assert any(isinstance(child, QuadMesh) for child in axes.get_children())
    assert axes.get_xlim() == (0.0, 7.0)


def _land(tmp_path: Path, colormap: str) -> LimelightProject:
    path = tmp_path / "land.ssrec"
    with ss.RecordingWriter(tmp_path / "land.h5", id="land") as out:
        out.image("cover", np.array([[0, 1], [2, 1]]), dtype="category",
                  categories={0: "water", 1: "forest", 2: "town"})
    out.spec.save(path)
    project = LimelightProject(title="T", authors=["Test"])
    project.add_dataset(read_dataset(path))
    project.add_figure(Figure(id="land", title="Land", panels=[Panel(
        artists=[ImageArtist(data="land", image="cover", colormap=colormap)])]))
    return project


def test_a_category_image_takes_tab10_and_names_its_categories(tmp_path: Path):
    figure = _render(_land(tmp_path, "tab10"), tmp_path, "land")
    _, colorbar = figure.axes
    assert [label.get_text() for label in colorbar.get_yticklabels()] == ["water", "forest", "town"]


def test_a_category_image_with_a_continuous_colormap_is_refused(tmp_path: Path):
    folder = _land(tmp_path, "viridis").write(tmp_path / "report.llf")
    with open_limelight(folder) as package:
        with pytest.raises(LimelightError, match="tab10"):
            validate_manifest_semantics(package.manifest_json(), package.datasets(), package.figures())


def test_a_captured_image_round_trips_through_a_figure_package(tmp_path: Path):
    fig, ax = mpl_subplots()
    image = ax.imshow(np.arange(6.0).reshape(2, 3), cmap="cividis")
    fig.colorbar(image, label="Level")
    fig.configure(id="img", title="Image")
    written = fig.write_pfig(tmp_path / "img.pfig")

    opened = pfig.open(written)
    [panel] = opened.package.figure.panels
    [artist] = panel.artists
    assert isinstance(artist, pfig.Image)
    assert (artist.colormap, artist.colorbar, artist.color_label) == ("cividis", True, "Level")
    assert panel.y.inverted is True
    assert [recording.images[0].name for recording in opened.held.values()] == [artist.image]
    opened.close()

    project = LimelightProject(title="T", authors=["Test"])
    project.add_figure_package(written)
    [spec] = project.figures
    [built] = spec.panels[0].artists
    assert (built.colormap, built.color_label) == ("cividis", "Level")
    figure = _render(project, tmp_path, "img")
    assert any(isinstance(child, AxesImage) for child in figure.axes[0].get_children())
    assert figure.axes[0].yaxis_inverted()


def test_ax_image_draws_a_recordings_image_and_records_it(tmp_path: Path):
    dataset = read_dataset(_recording(tmp_path, np.arange(4.0).reshape(2, 2)))
    fig, ax = mpl_subplots()
    with warnings.catch_warnings():
        warnings.simplefilter("error", MplCaptureWarning)
        ax.image(dataset, "frame", colormap="plasma", color_label="Light")
    project = LimelightProject(title="T", authors=["Test"])
    project.add_dataset(dataset)
    spec = project.add_figure(fig.configure(id="cam", title="Camera"))
    [artist] = spec.panels[0].artists
    assert (artist.data, artist.image, artist.colormap, artist.color_label) == ("camera", "frame", "plasma", "Light")
    figure = _render(project, tmp_path, "cam")
    assert figure.axes[1].get_ylabel() == "Light"


def test_an_image_prints_in_the_pdf(tmp_path: Path):
    pytest.importorskip("PySide6")
    pytest.importorskip("typst")
    from limelight import cli
    from limelight.pdf_export import default_pdf_path

    fig, ax = mpl_subplots()
    ax.pcolormesh(np.arange(5.0), np.arange(4.0), np.arange(12.0).reshape(3, 4), cmap="RdBu")
    project = LimelightProject(title="T", authors=["Test"])
    project.add_figure(fig.configure(id="mesh", title="Mesh"))
    project.add_figure_view(view_of(project, "mesh", id="mesh-view"))
    project.set_story_markdown("# Report\n\n@figure(mesh-view)\n", base_dir=tmp_path)
    folder = project.write(tmp_path / "report.llf")
    assert cli.main(["pdf", str(folder)]) == 0
    assert default_pdf_path(folder).read_bytes().startswith(b"%PDF")


def test_an_image_beside_a_shared_datasets_series_is_found(tmp_path: Path):
    # A figure whose only columns are a shared dataset's still names the
    # recordings capture wrote by the figure's own dataset id.
    path = tmp_path / "signal.ssrec"
    with ss.RecordingWriter(tmp_path / "signal.h5", id="signal") as out:
        out.table("signal", columns=[ss.Column("v", "double")], x=ss.Range(0.0, 1.0), x_name="t")
        out.write("signal", {"v": np.arange(10.0)})
    out.spec.save(path)
    signal = read_dataset(path)
    fig, (top, bottom) = mpl_subplots(2, 1, sharex=True)
    top.pcolormesh(np.arange(11.0), np.arange(3.0), np.ones((2, 10)))
    bottom.series(signal, "v")
    project = LimelightProject(title="T", authors=["Test"])
    project.add_dataset(signal)
    spec = project.add_figure(fig.configure(id="both", title="Both"))
    [image] = spec.panels[0].artists
    assert image.data in {dataset.id for dataset in project.datasets}
    _render(project, tmp_path, "both")
