"""Remote (`url`) data through seriessource (5.5, 15.4): the writer records
the url, its SHA-256 and size; the app reads with `ss.downloads("never")`
and downloads only through its windows, asking per host; `verify` leaves a
file not downloaded UNCHECKED; host decisions live in seriessource's
hosts.json, where limelight's old settings migrate once. The protocol
(sign-in, redirects, retries, tokens) is seriessource's, tested there."""

from __future__ import annotations

import hashlib
import os
import zipfile
from pathlib import Path

import h5py
import numpy as np
import pytest
import seriessource as ss
from conftest import Reply
from seriessource import signin
from seriessource.fetching import is_downloaded

from limelight import Figure, cli, hdf_dataset, settings
from limelight.app import LimelightRuntime
from limelight.datasets import files_of
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics, verify_datasets
from limelight.signing import generate_ed25519_keypair, verify_manifest_signatures
from limelight.writer import Index, LimelightProject, TimeSeriesArtist, hdf_array

URL = "https://data.example.org/recordings/rec.h5"


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    previous = ss.downloads()
    yield
    ss.downloads(previous)


def _h5(path: Path) -> Path:
    with h5py.File(path, "w") as handle:
        handle["/v"] = np.arange(1000, dtype=np.float64)
    return path


def _dataset(h5: Path, **kwargs):
    return hdf_dataset(id="rec", hdf5_path=h5, y_arrays=[hdf_array("v", "/v")], index=Index.regular_int(0, 1),
                       url=URL, **kwargs)


def _package(tmp_path: Path, *, signers=(), name: str = "pkg.llf") -> tuple[Path, Path]:
    h5 = _h5(tmp_path / "rec.h5")
    project = LimelightProject(title="remote", authors=["Test"])
    project.add_dataset(_dataset(h5, signers=signers))
    project.add_figure(Figure.line(id="f", title="f", data="rec", x="", y=[], time_series=[TimeSeriesArtist(data="rec", array="v")]))
    project.write(tmp_path / name)
    return tmp_path / name, h5


def _url(h5: Path) -> ss.Url:
    data = h5.read_bytes()
    return ss.Url(URL, hashlib.sha256(data).hexdigest(), len(data))


# --- the writer -----------------------------------------------------------------


@pytest.mark.parametrize("name", ["pkg.llf", "pkg.limelight"])
def test_the_writer_records_url_digest_and_size_and_leaves_the_file_out(tmp_path: Path, name: str) -> None:
    folder, h5 = _package(tmp_path, name=name)
    with open_limelight(folder) as package:
        manifest = package.manifest_json()
        datasets = package.datasets(manifest)
        validate_manifest_semantics(manifest, datasets)
    [file] = files_of(datasets["rec"])
    assert file == _url(h5)
    # Checked like any array (15.2): the url's blocks were read from the local copy.
    assert datasets["rec"].tables[0].parts[0].known_count() == 1000
    if name.endswith(".limelight"):
        with zipfile.ZipFile(folder) as archive:
            assert [n for n in archive.namelist() if n.startswith("datasets/")] == ["datasets/rec.ssrec"]
    else:
        assert sorted(p.name for p in (folder / "datasets").iterdir()) == ["rec.ssrec"]


def test_a_url_without_a_local_copy_is_downloaded_once_to_be_checked(tmp_path: Path, https_server) -> None:
    h5 = _h5(tmp_path / "served.h5")
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    url = _url(h5)
    dataset = hdf_dataset(id="rec", y_arrays=[hdf_array("v", "/v")], index=Index.regular_int(0, 1),
                          url=URL, sha256=url.sha256, size_bytes=url.size_bytes)
    assert len(https_server.requests_to("/recordings/rec.h5")) == 1
    assert is_downloaded(url) and dataset["v"][5] == 5.0
    with pytest.raises(ValueError, match="sha256 and size_bytes"):
        hdf_dataset(id="rec", y_arrays=[hdf_array("v", "/v")], url=URL)


def test_only_an_https_url_is_accepted(tmp_path: Path) -> None:
    with pytest.raises(Exception, match="https"):
        hdf_dataset(id="rec", hdf5_path=_h5(tmp_path / "rec.h5"), y_arrays=[hdf_array("v", "/v")],
                    url="http://data.example.org/rec.h5")


# --- the app ----------------------------------------------------------------------


def test_the_runtime_reads_without_downloading(tmp_path: Path, https_server) -> None:
    folder, h5 = _package(tmp_path)
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    ss.downloads("never")
    with open_limelight(folder) as package:
        runtime = LimelightRuntime(package, package.manifest_json())
        try:
            [(dataset_id, url)] = runtime.urls()
            assert dataset_id == "rec" and url == _url(h5)
            preview = runtime.table_preview("rec", None)
            assert preview.rows == [] and URL in preview.unavailable
            assert https_server.seen == []
            ss.fetch(url)
            preview = runtime.table_preview("rec", None, limit=3)
            assert [row[-1] for row in preview.rows] == ["0.0", "1.0", "2.0"]
        finally:
            runtime.close()


def test_a_series_not_downloaded_is_blanked_with_the_download_action(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from matplotlib.figure import Figure as MplFigure

    from limelight.qt_app import _render_figure_view_to_matplotlib_figure

    folder, _ = _package(tmp_path)
    ss.downloads("never")
    with open_limelight(folder) as package:
        runtime = LimelightRuntime(package, package.manifest_json())
        try:
            figure = MplFigure()
            _render_figure_view_to_matplotlib_figure(runtime, figure, "f")
        finally:
            runtime.close()
    texts = [text.get_text() for axes in figure.axes for text in axes.texts]
    assert any(text.startswith("rec: not downloaded") and "Download" in text for text in texts), texts


# --- verify -------------------------------------------------------------------------


def test_verify_leaves_an_undownloaded_file_unchecked(tmp_path: Path, capsys) -> None:
    folder, h5 = _package(tmp_path)
    with open_limelight(folder) as package:
        datasets = package.datasets()
        [note] = verify_datasets(datasets)
        assert URL in note and note.startswith("rec:")
    # Nobody allowed data.example.org: verify fetches nothing.
    assert cli.main(["verify", str(folder)]) == 0
    assert "UNCHECKED" in capsys.readouterr().out


def test_verify_fetches_from_an_allowed_host(tmp_path: Path, https_server, capsys) -> None:
    folder, h5 = _package(tmp_path)
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    ss.downloads.decide("data.example.org", "allow")
    assert cli.main(["verify", str(folder)]) == 0
    assert "UNCHECKED" not in capsys.readouterr().out


def test_verify_with_allow_downloads_fetches_and_checks(tmp_path: Path, https_server, capsys) -> None:
    folder, h5 = _package(tmp_path)
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    assert cli.main(["verify", "--allow-downloads", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "UNCHECKED" not in out and f"OK {folder}" in out
    assert is_downloaded(_url(h5))


def test_verify_fails_when_the_served_file_is_not_the_one_described(tmp_path: Path, https_server, capsys) -> None:
    folder, h5 = _package(tmp_path)
    https_server.route("GET", URL, Reply(200, b"x" * h5.stat().st_size))
    assert cli.main(["verify", "--allow-downloads", str(folder)]) == 1
    assert not is_downloaded(_url(h5))


def test_blocked_hosts_are_refused_even_with_allow_downloads(tmp_path: Path, https_server, capsys) -> None:
    folder, h5 = _package(tmp_path)
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    ss.downloads.decide("data.example.org", "block")
    cli.main(["verify", "--allow-downloads", str(folder)])
    assert https_server.seen == []
    assert "UNCHECKED" in capsys.readouterr().out


def test_signatures_on_a_remote_file_verify_without_downloading_it(tmp_path: Path) -> None:
    private_key, _ = generate_ed25519_keypair()
    folder, _ = _package(tmp_path, signers=[("Tester", private_key)])
    with open_limelight(folder) as package:
        manifest = package.manifest_json()
        [check] = verify_manifest_signatures(package, manifest, package.datasets(manifest))
    assert check.ok and check.document_path == "dataset 'rec'"


# --- host decisions ------------------------------------------------------------------


def test_old_host_settings_migrate_once_and_blocked_wins() -> None:
    settings.save_app_settings({
        "downloadHosts": {"allowed": ["a.example.org", "Both.example.org."], "blocked": ["both.example.org"]},
        "trustedDownloadHosts": ["Example.org.", "not a host"],
        "other": 1,
    })
    ss.downloads.decide("a.example.org", "block")  # decided in hosts.json already: kept
    settings.migrate_host_decisions()
    assert ss.downloads.decisions() == {
        "a.example.org": "block", "both.example.org": "block", "example.org": "allow",
    }
    saved = settings.load_app_settings()
    assert saved == {"other": 1}
    settings.migrate_host_decisions()  # nothing left to move
    assert len(ss.downloads.decisions()) == 3


# --- the windows ---------------------------------------------------------------------


@pytest.fixture
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import limelight.qt_app  # noqa: F401
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_the_settings_dialog_lists_and_forgets_hosts(qt_app) -> None:
    from limelight.qt_downloads import SettingsDialog

    ss.downloads.decide("a.example.org", "allow")
    ss.downloads.decide("b.example.org", "block")
    dialog = SettingsDialog(store=signin.TokenStore(keyring_backend=None))
    texts = [dialog.host_list.item(row).text() for row in range(dialog.host_list.count())]
    assert texts == ["a.example.org · Allowed", "b.example.org · Blocked"]
    dialog.host_list.setCurrentRow(1)
    dialog.forget_selected_host()
    assert ss.downloads.decisions() == {"a.example.org": "allow"}


def test_downloaded_data_can_be_deleted(tmp_path: Path, https_server) -> None:
    h5 = _h5(tmp_path / "rec.h5")
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    ss.fetch(_url(h5))
    assert is_downloaded(_url(h5))
    ss.delete_downloads()
    assert not is_downloaded(_url(h5))


def _runtime(folder: Path):
    package = open_limelight(folder)
    return package, LimelightRuntime(package, package.manifest_json())


def test_an_allowed_host_is_downloaded_without_asking(qt_app, tmp_path: Path, monkeypatch, https_server) -> None:
    from limelight import qt_downloads

    folder, h5 = _package(tmp_path)
    ss.downloads.decide("data.example.org", "allow")
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    monkeypatch.setattr(qt_downloads.ConsentDialog, "exec", lambda self: pytest.fail("asked"))
    package, runtime = _runtime(folder)
    try:
        bar = qt_downloads.RemoteDataBar()
        assert qt_downloads.fetch_remote_files(None, runtime, bar=bar) is True
        assert is_downloaded(_url(h5))
        assert "Data from data.<b>example.org</b>" in bar.text()
    finally:
        runtime.close()
        package.close()


def test_an_allowed_parent_domain_does_not_cover_a_subdomain(qt_app, tmp_path: Path, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    from limelight import qt_downloads

    folder, _ = _package(tmp_path)
    ss.downloads.decide("example.org", "allow")
    asked: list[list[str]] = []

    def decline(dialog) -> int:
        asked.append(sorted(dialog.remember_boxes))
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(qt_downloads.ConsentDialog, "exec", decline)
    package, runtime = _runtime(folder)
    try:
        assert qt_downloads.fetch_remote_files(None, runtime) is False
    finally:
        runtime.close()
        package.close()
    assert asked == [["data.example.org"]]


def test_the_reader_is_asked_and_can_remember_allow(qt_app, tmp_path: Path, monkeypatch, https_server) -> None:
    from PySide6.QtWidgets import QDialog

    from limelight import qt_downloads

    folder, h5 = _package(tmp_path)
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    seen_before_consent: list[int] = []

    def accept_and_remember(dialog) -> int:
        seen_before_consent.append(len(https_server.seen))
        for box in dialog.remember_boxes.values():
            box.setChecked(True)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(qt_downloads.ConsentDialog, "exec", accept_and_remember)
    package, runtime = _runtime(folder)
    try:
        qt_downloads.fetch_remote_files(None, runtime)
        assert is_downloaded(_url(h5))
    finally:
        runtime.close()
        package.close()
    assert seen_before_consent == [0]  # nothing left the machine before the answer
    assert ss.downloads.decisions() == {"data.example.org": "allow"}


def test_dont_download_and_remember_blocks_the_host(qt_app, tmp_path: Path, monkeypatch, https_server) -> None:
    from PySide6.QtWidgets import QDialog

    from limelight import qt_downloads

    folder, _ = _package(tmp_path)

    def decline_and_remember(dialog) -> int:
        for box in dialog.remember_boxes.values():
            box.setChecked(True)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(qt_downloads.ConsentDialog, "exec", decline_and_remember)
    package, runtime = _runtime(folder)
    try:
        qt_downloads.fetch_remote_files(None, runtime)
        monkeypatch.setattr(qt_downloads.ConsentDialog, "exec", lambda self: pytest.fail("asked"))
        bar = qt_downloads.RemoteDataBar()
        assert qt_downloads.fetch_remote_files(None, runtime, bar=bar) is False
        assert "Blocked" in bar.text()
    finally:
        runtime.close()
        package.close()
    assert https_server.seen == []
    assert ss.downloads.decisions() == {"data.example.org": "block"}


def test_a_declined_download_fetches_nothing(qt_app, tmp_path: Path, monkeypatch, https_server) -> None:
    from PySide6.QtWidgets import QDialog

    from limelight import qt_downloads

    folder, h5 = _package(tmp_path)
    monkeypatch.setattr(qt_downloads.ConsentDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    package, runtime = _runtime(folder)
    try:
        qt_downloads.fetch_remote_files(None, runtime)
        assert not is_downloaded(_url(h5))
    finally:
        runtime.close()
        package.close()
    assert https_server.seen == []
    assert ss.downloads.decisions() == {}


def test_the_window_is_shown_before_anything_is_fetched(qt_app, tmp_path: Path, monkeypatch, https_server) -> None:
    """RV-1: the first open, and Reload, show the window (and its bar) before asking or fetching."""
    import time

    from PySide6.QtWidgets import QDialog

    from limelight import qt_downloads
    from limelight.qt_app import LimelightWindow

    folder, h5 = _package(tmp_path)
    https_server.route("GET", URL, Reply(200, h5.read_bytes()))
    visible_when_asked: list[tuple[bool, bool]] = []

    def accept(dialog) -> int:
        window = dialog.parent()
        visible_when_asked.append((window.isVisible(), window._remote_bar_toolbar.isVisible()))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(qt_downloads.ConsentDialog, "exec", accept)
    with open_limelight(folder) as package:
        window = LimelightWindow(package, package.manifest_json())
        try:
            assert visible_when_asked == [] and https_server.seen == []
            window.show()
            deadline = time.monotonic() + 10
            while not visible_when_asked and time.monotonic() < deadline:
                qt_app.processEvents()
            assert visible_when_asked == [(True, True)]
            assert "Data from data.<b>example.org</b>" in window.remote_bar.text()
        finally:
            window.close()
            window.runtime.close()


# --- sign-in in the CLI ---------------------------------------------------------------


def test_login_fails_without_a_keychain(capsys) -> None:
    assert cli.main(["login", URL]) == 1
    assert "no keychain" in capsys.readouterr().err
