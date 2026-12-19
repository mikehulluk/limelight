from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from .errors import LimelightError

if TYPE_CHECKING:
    from .manifest import Manifest
    from .reader import LimelightPackage

ALGORITHM = "ed25519"


class SigningError(LimelightError):
    """Raised when a document cannot be signed or verified."""


@dataclass(frozen=True)
class DocumentSignature:
    signer: str
    public_key_b64: str
    signature_b64: str
    signed_digest: str
    algorithm: str = ALGORITHM
    signed_at: str | None = None


@dataclass(frozen=True)
class SignatureCheck:
    document_path: str
    signer: str
    ok: bool
    reason: str | None = None


def generate_ed25519_keypair() -> tuple[bytes, bytes]:
    """Return (private_key_bytes, public_key_bytes), both raw 32-byte encodings."""
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    private_bytes = private_key.private_bytes(
        encoding=Encoding.Raw, format=PrivateFormat.Raw, encryption_algorithm=NoEncryption()
    )
    public_bytes = public_key.public_bytes(encoding=Encoding.Raw, format=PublicFormat.Raw)
    return private_bytes, public_bytes


def sign_document(
    content: bytes,
    *,
    signer: str,
    private_key_bytes: bytes,
    signed_at: str | None = None,
) -> DocumentSignature:
    return sign_digest(hashlib.sha256(content).digest(), signer=signer, private_key_bytes=private_key_bytes, signed_at=signed_at)


def sign_digest(
    digest: bytes,
    *,
    signer: str,
    private_key_bytes: bytes,
    signed_at: str | None = None,
) -> DocumentSignature:
    """As sign_document, given the document's SHA-256 rather than its bytes.

    A signature is over the digest, so a remote file the writer has no copy
    of is signed from the digest its manifest declares.
    """
    if len(digest) != 32:
        raise SigningError("a SHA-256 digest is 32 bytes")
    private_key = Ed25519PrivateKey.from_private_bytes(private_key_bytes)
    signature_bytes = private_key.sign(digest)
    public_bytes = private_key.public_key().public_bytes(encoding=Encoding.Raw, format=PublicFormat.Raw)
    return DocumentSignature(
        signer=signer,
        public_key_b64=base64.b64encode(public_bytes).decode("ascii"),
        signature_b64=base64.b64encode(signature_bytes).decode("ascii"),
        signed_digest=digest.hex(),
        signed_at=signed_at,
    )


def verify_document_signature(content: bytes, signature: DocumentSignature) -> tuple[bool, str | None]:
    return verify_digest_signature(hashlib.sha256(content).digest(), signature)


def verify_digest_signature(digest: bytes, signature: DocumentSignature) -> tuple[bool, str | None]:
    """As verify_document_signature, given the document's SHA-256 rather than its bytes.

    A signature is over the digest, so a remote file's signatures can be
    checked against the digest its manifest declares without downloading it;
    a download is only kept if it has that digest.
    """
    if signature.algorithm != ALGORITHM:
        return False, f"unsupported signature algorithm {signature.algorithm!r}"

    if digest.hex() != signature.signed_digest:
        return False, "content changed since signing"

    try:
        public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(signature.public_key_b64))
        public_key.verify(base64.b64decode(signature.signature_b64), digest)
    except (InvalidSignature, ValueError):
        return False, "signature does not verify"

    return True, None


def signature_to_json(signature: DocumentSignature) -> dict[str, Any]:
    """A signature as its JSON object, as a recording's `.ssrec` and the
    manifest's story hold it."""
    payload = {
        "signer": signature.signer,
        "algorithm": signature.algorithm,
        "publicKey": signature.public_key_b64,
        "signature": signature.signature_b64,
        "signedDigest": signature.signed_digest,
    }
    if signature.signed_at is not None:
        payload["signedAt"] = signature.signed_at
    return payload


def signature_from_json(payload: Mapping[str, Any]) -> DocumentSignature:
    """A signature from its JSON object (`signature_to_json`)."""
    return DocumentSignature(
        signer=payload["signer"],
        algorithm=payload["algorithm"],
        public_key_b64=payload["publicKey"],
        signature_b64=payload["signature"],
        signed_digest=payload["signedDigest"],
        signed_at=payload.get("signedAt"),
    )


def verify_manifest_signatures(
    package: "LimelightPackage", manifest: "Manifest", datasets: dict[str, Any]
) -> list[SignatureCheck]:
    """Every signature the package carries: each dataset's (in its .ssrec,
    over seriessource's `signing_digest()`, which covers its values through
    their block checks), and the story's (over its file's SHA-256)."""
    checks: list[SignatureCheck] = []
    for dataset_id, spec in datasets.items():
        if spec.signatures:
            checks.extend(
                _verify_digest_signatures(f"dataset {dataset_id!r}", spec.signing_digest(),
                                          [signature_from_json(payload) for payload in spec.signatures])
            )

    story = manifest.story
    checks.extend(_verify_document_signatures(package, story.document_path, story.signatures))

    return checks


def _verify_document_signatures(
    package: "LimelightPackage", document_path: str, signatures: Sequence[DocumentSignature]
) -> list[SignatureCheck]:
    if not signatures:
        return []

    return _verify_digest_signatures(
        document_path, hashlib.sha256(package.read_bytes(document_path)).digest(), signatures
    )


def _verify_digest_signatures(
    document_path: str, digest: bytes, signatures: Sequence[DocumentSignature]
) -> list[SignatureCheck]:
    checks: list[SignatureCheck] = []
    for signature in signatures:
        ok, reason = verify_digest_signature(digest, signature)
        checks.append(SignatureCheck(document_path=document_path, signer=signature.signer, ok=ok, reason=reason))
    return checks
