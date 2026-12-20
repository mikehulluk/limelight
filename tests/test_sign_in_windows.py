"""limelight's windows for seriessource's downloads and sign-in: the
consent dialog, the sign-in dialog, the app signing in on the GUI thread,
and `LL login` / `LL logout`. The protocol itself (discovery, the device
flow, redirects, tokens) is seriessource's and tested there."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import seriessource as ss
from conftest import FakeKeyring, Reply, Seen
from seriessource import signin
from seriessource.signin import DEVICE_CODE_GRANT, Device, SignInPlan, Token, TokenStore

from limelight import cli

HOST = "https://data.example.org"
RESOURCE = f"{HOST}/api/v1"
METADATA_URL = f"{HOST}/.well-known/oauth-protected-resource/api/v1"
BODY = b"hdf5 bytes " * 1000
SHA = hashlib.sha256(BODY).hexdigest()
FILE_URL = f"{RESOURCE}/files/node7/{SHA}"
TOKEN = "good-access-token-0123456789-SECRET"
CHALLENGE = f'Bearer resource_metadata="{METADATA_URL}"'
GRANTED = Reply(200, {"access_token": TOKEN, "token_type": "Bearer", "expires_in": 3600, "account": "x@y"})


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _url(url: str = FILE_URL, body: bytes = BODY) -> ss.Url:
    return ss.Url(url, hashlib.sha256(body).hexdigest(), len(body))


def _protected(token: str = TOKEN, body: bytes = BODY):
    def serve(seen: Seen) -> Reply:
        if seen.headers.get("Authorization") == f"Bearer {token}":
            return Reply(200, body)
        error = ', error="invalid_token"' if "Authorization" in seen.headers else ""
        return Reply(401, b"", {"WWW-Authenticate": CHALLENGE + error})

    return serve


def _site(server) -> None:
    """A protected site: the file, its metadata, the issuer and its endpoints."""
    server.route("GET", FILE_URL, _protected())
    server.route("GET", METADATA_URL,
                 Reply(200, {"resource": RESOURCE, "authorization_servers": [HOST], "scopes_supported": ["read"]}))
    server.route("GET", f"{HOST}/.well-known/oauth-authorization-server", Reply(200, {
        "issuer": HOST,
        "device_authorization_endpoint": f"{HOST}/oauth/device_authorization",
        "token_endpoint": f"{HOST}/oauth/token",
        "revocation_endpoint": f"{HOST}/oauth/revoke",
        "grant_types_supported": [DEVICE_CODE_GRANT],
    }))
    server.route("POST", f"{HOST}/oauth/device_authorization", Reply(200, {
        "device_code": "device-code-SECRET", "user_code": "BKDF-QRTW",
        "verification_uri": f"{HOST}/show/devices/approve", "expires_in": 600, "interval": 5,
    }))
    server.route("POST", f"{HOST}/oauth/token", GRANTED)
    server.route("POST", f"{HOST}/oauth/revoke", Reply(200, b""))


@pytest.fixture
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import limelight.qt  # noqa: F401
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_blocked_beats_allowed_and_unknown_hosts_are_asked() -> None:
    from limelight.download_policy import plan

    ss.downloads.decide("a.example.org", "block")
    ss.downloads.decide("b.example.org", "allow")
    wanted = [
        ("one", _url("https://a.example.org/x.h5", b"x")),
        ("two", _url("https://b.example.org/y.h5", b"y")),
        ("three", _url("https://c.example.org/z.h5", b"z")),
    ]
    hosts = plan(wanted)
    assert list(hosts.blocked) == ["a.example.org"]
    assert list(hosts.allowed) == ["b.example.org"]
    assert list(hosts.to_ask) == ["c.example.org"]
    assert [title for title, _ in hosts.approved(also_to_ask=False)] == ["two"]
    assert [title for title, _ in hosts.approved(also_to_ask=True)] == ["two", "three"]


def test_a_host_is_named_as_seriessource_names_it() -> None:
    from limelight.download_policy import plan

    ss.downloads.decide("xn--bcher-kva.example", "allow")
    hosts = plan([("one", _url("https://BÜCHER.example./x.h5"))])
    assert list(hosts.allowed) == ["xn--bcher-kva.example"]


def test_the_consent_dialog_decisions(qt_app) -> None:
    from limelight.qt import downloads as qt_downloads
    from limelight.download_policy import consent_decisions

    assert consent_decisions(True, ["a.example.org"]) == {"a.example.org": "allow"}
    assert consent_decisions(False, ["a.example.org"]) == {"a.example.org": "block"}
    assert consent_decisions(True, []) == {}

    dialog = qt_downloads.ConsentDialog(None, {
        "data.instrument.example.org": [("rec", _url("https://data.instrument.example.org/a.h5"))],
        "xn--bcher-kva.example.org": [("b", _url("https://xn--bcher-kva.example.org/b.h5"))],
    })
    # No default button: Enter does nothing.
    assert not dialog.download_button.isDefault() and not dialog.download_button.autoDefault()
    assert not dialog.dont_button.isDefault() and not dialog.dont_button.autoDefault()
    assert dialog.host_labels["data.instrument.example.org"].text() == "data.instrument.<b>example.org</b>"
    assert dialog.host_labels["xn--bcher-kva.example.org"].text() == "xn--bcher-kva.<b>example.org</b> (bücher.example.org)"
    dialog.remember_boxes["data.instrument.example.org"].setChecked(True)
    assert dialog.decisions(False) == {"data.instrument.example.org": "block"}


def _device() -> Device:
    plan = SignInPlan(resource=RESOURCE, issuer=HOST, device_authorization_endpoint=f"{HOST}/d",
                      token_endpoint=f"{HOST}/t", revocation_endpoint=None, scope="read")
    return Device(plan, "d", "BKDF-QRTW", f"{HOST}/show/devices/approve", 600, 5)


def _wait_for(dialog, qt_app) -> None:
    import time

    deadline = time.monotonic() + 5
    while dialog.isVisible() and dialog.status_label.text().startswith("Waiting") and time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.01)


def test_the_sign_in_dialog_opens_the_plain_link_and_takes_the_token(qt_app) -> None:
    from limelight.qt import downloads as qt_downloads

    opened: list[str] = []
    dialog = qt_downloads.SignInDialog(
        None, _device(), keychain_available=True, open_url=opened.append,
        poll=lambda *a, **k: Token(resource=RESOURCE, access_token=TOKEN),
    )
    assert not dialog.cancel_button.isDefault() and not dialog.copy_button.autoDefault()
    assert dialog.code_label.text() == "BKDF-QRTW"
    dialog.show()
    _wait_for(dialog, qt_app)
    assert opened == [f"{HOST}/show/devices/approve"]
    assert dialog.token is not None and dialog.result() == dialog.DialogCode.Accepted


def test_the_sign_in_dialog_shows_a_denial(qt_app) -> None:
    from limelight.qt import downloads as qt_downloads

    def denied(*_a, **_k):
        raise ss.SignInDenied("Denied")

    dialog = qt_downloads.SignInDialog(None, _device(), keychain_available=False, open_url=lambda _u: None, poll=denied)
    assert not dialog.remember_box.isEnabled() and not dialog.remember()
    dialog.show()
    _wait_for(dialog, qt_app)
    assert dialog.status_label.text() == "Denied" and dialog.token is None
    dialog.reject()


def test_the_app_signs_in_on_the_gui_thread_and_retries_the_file(qt_app, https_server, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    from limelight.qt import downloads as qt_downloads

    _site(https_server)
    ss.downloads.decide("data.example.org", "allow")
    store = TokenStore(keyring_backend=None)
    monkeypatch.setattr(signin, "_store", store)
    shown: list[str] = []

    def approve(dialog) -> int:
        shown.append(dialog.device.user_code)
        dialog.token = signin.poll(dialog.device)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(qt_downloads.SignInDialog, "exec", approve)

    class Runtime:
        datasets = {"rec": SimpleNamespace(title="Recording")}

        def urls(self):
            return [("rec", _url())]

    bar = qt_downloads.RemoteDataBar()
    assert qt_downloads.fetch_remote_files(None, Runtime(), bar=bar, store=store) is True
    assert shown == ["BKDF-QRTW"]
    assert _url().downloaded()
    assert "signed in as x@y" in bar.text() and RESOURCE in bar.sign_out_buttons


def test_login_and_logout_with_a_keychain(https_server, capsys, monkeypatch) -> None:
    _site(https_server)
    keychain = FakeKeyring()
    monkeypatch.setattr(signin, "_store", TokenStore(keyring_backend=keychain))
    assert cli.main(["login", FILE_URL]) == 0
    err = capsys.readouterr().err
    assert "BKDF-QRTW" in err and f"{HOST}/show/devices/approve" in err and TOKEN not in err
    assert TokenStore(keyring_backend=keychain).get(RESOURCE) is not None
    assert cli.main(["logout", RESOURCE]) == 0
    assert TokenStore(keyring_backend=keychain).get(RESOURCE) is None
    assert https_server.requests_to("/oauth/revoke")


def test_the_cli_says_to_log_in_on_a_401(tmp_path: Path, https_server, capsys) -> None:
    from limelight.errors import LimelightError

    _site(https_server)
    spec = SimpleNamespace(urls=lambda: [_url()])
    with pytest.raises(LimelightError, match=f"run: LL login {FILE_URL}"):
        cli._download([spec], True)


def test_the_cli_uses_a_stored_token(https_server, monkeypatch) -> None:
    _site(https_server)
    signin.store().put(Token(resource=RESOURCE, access_token=TOKEN), remember=False)
    ss.downloads.decide("data.example.org", "allow")
    spec = SimpleNamespace(urls=lambda: [_url()])
    cli._download([spec], False)
    assert _url().downloaded()
