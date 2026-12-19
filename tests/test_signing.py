from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import seriessource as ss

from limelight import csv_dataset
from limelight.errors import LimelightError
from limelight.reader import open_limelight
from limelight.semantic import verify_datasets
from limelight.signing import (
    signature_from_json,
    generate_ed25519_keypair,
    sign_document,
    verify_digest_signature,
    verify_document_signature,
    verify_manifest_signatures,
)
from limelight.writer import LimelightProject


def test_sign_and_verify_round_trip() -> None:
    private_key, _ = generate_ed25519_keypair()
    content = b"hello world"

    signature = sign_document(content, signer="alice", private_key_bytes=private_key)
    ok, reason = verify_document_signature(content, signature)

    assert ok
    assert reason is None


def test_verify_detects_tampered_content() -> None:
    private_key, _ = generate_ed25519_keypair()
    signature = sign_document(b"hello world", signer="alice", private_key_bytes=private_key)

    ok, reason = verify_document_signature(b"hello worlD", signature)

    assert not ok
    assert reason == "content changed since signing"


def test_verify_detects_wrong_key() -> None:
    private_key, _ = generate_ed25519_keypair()
    other_private_key, other_public_key = generate_ed25519_keypair()
    content = b"hello world"

    signature = sign_document(content, signer="alice", private_key_bytes=private_key)

    import base64
    from dataclasses import replace

    swapped = replace(signature, public_key_b64=base64.b64encode(other_public_key).decode("ascii"))

    ok, reason = verify_document_signature(content, swapped)

    assert not ok
    assert reason == "signature does not verify"


def _signed_package(tmp_path: Path) -> Path:
    private_key, _ = generate_ed25519_keypair()
    project = LimelightProject(title="Signing Test", authors=["Test"])
    project.add_dataset(csv_dataset(
        id="prices",
        columns={"value": [1, 2, 3]},
        signers=[("alice", private_key)],
    ))
    out_dir = tmp_path / "pkg.llf"
    project.write(out_dir)
    return out_dir


def _checks(folder: Path):
    with open_limelight(folder) as package:
        manifest = package.manifest()
        return verify_manifest_signatures(package, manifest, package.datasets())


def test_end_to_end_signed_dataset(tmp_path: Path) -> None:
    [check] = _checks(_signed_package(tmp_path))

    assert check.ok
    assert check.signer == "alice"
    assert check.document_path == "dataset 'prices'"


def test_a_dataset_signature_is_over_the_spec_signing_digest(tmp_path: Path) -> None:
    folder = _signed_package(tmp_path)
    spec = ss.load(folder / "datasets" / "prices.ssrec")
    [signature] = spec.signatures

    ok, reason = verify_digest_signature(spec.signing_digest(), signature_from_json(dict(signature)))

    assert ok, reason
    # The field names what it holds: the digest signed, not seriessource's contentSha256.
    assert signature["signedDigest"] == spec.signing_digest().hex() != spec.content_sha256()
    assert "contentSha256" not in signature


def test_a_changed_title_breaks_the_dataset_signature(tmp_path: Path) -> None:
    folder = _signed_package(tmp_path)
    path = folder / "datasets" / "prices.ssrec"
    spec = ss.load(path)
    replace(spec, title="Not what alice signed").save(path, overwrite=True)

    [check] = _checks(folder)

    assert not check.ok
    assert check.reason == "content changed since signing"


def test_changed_values_fail_verify_though_the_signature_still_verifies(tmp_path: Path) -> None:
    # The signature covers the spec, and the spec covers the values through
    # its block checks: verify reads every block, so a change is caught there.
    folder = _signed_package(tmp_path)
    csv = folder / "datasets" / "prices.csv"
    csv.write_text(csv.read_text().replace("3", "4"))

    with open_limelight(folder) as package:
        datasets = package.datasets()
        with pytest.raises(LimelightError, match="dataset 'prices'"):
            verify_datasets(datasets)
