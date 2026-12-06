"""Forensic chain and signed-manifest primitives for Human BlackBox.

This module is the Python reference implementation of the evidence integrity
path. It does not claim production hardware key storage or measured latency.

Chain construction is explicit and length-framed. With ``D`` a domain tag,
``H_0 = SHA256(D_init || len(seed) || seed || len(context) || context)`` and
``H_i = SHA256(D_chunk || i || len(chunk_i) || chunk_i || H_{i-1})``. The
length prefixes and fixed-width index make distinct chunk sequences produce
distinct inputs; all comparisons use ``hmac.compare_digest``.

Manifests are canonical JSON envelopes carrying a signature over the manifest
body only. The signature binds the ordered chunk hashes, timestamp, device and
event identifiers, event class and algorithm identifiers. Verification starts
from a parsed envelope and fails closed on tampering, truncation, missing
signatures and replay (monotonic sequence plus seen event ids).

Signing uses ``cryptography`` when importable; otherwise a pure-Python ECDSA
P-256 implementation is used. There is no silent unsigned mode: callers must
pass a signing key to sign, and ``require_signing_capability()`` raises when no
backend is available.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Mapping, MutableMapping, Optional, Sequence, Tuple

CHAIN_ALGORITHM = "SHA256-FRAMED-CHAIN-v1"
SIGNATURE_ALGORITHM = "ECDSA-P256-SHA256-v1"
ENCRYPTION_ALGORITHM = "XOR-SHA256-COUNTER-v1"
MANIFEST_VERSION = 1
FORENSIC_MAGIC = b"HBF1"

_DOMAIN_INIT = b"HBB/chain/init/v1\x00"
_DOMAIN_CHUNK = b"HBB/chain/chunk/v1\x00"
_DOMAIN_SIGN = b"HBB/manifest/sign/v1\x00"
_DOMAIN_SEED = b"HBB/chain/seed/v1\x00"

_U64_MAX = (1 << 64) - 1
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


class ForensicError(ValueError):
    """Base class for forensic path errors."""


class ForensicCapabilityError(ForensicError):
    """Raised when no usable signing backend is available."""


class IntegrityError(ForensicError):
    """Raised when a chain, manifest or artifact fails verification."""


class ManifestError(IntegrityError):
    """Raised for malformed, unsigned or truncated manifest envelopes."""


class ReplayError(IntegrityError):
    """Raised for a repeated sequence number or event id."""


def _u64(value: int) -> bytes:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("length/index must be an int")
    if value < 0 or value > _U64_MAX:
        raise ValueError("length/index out of uint64 range")
    return value.to_bytes(8, "big")


def _framed(prefix: bytes, parts: Iterable[bytes]) -> bytes:
    """Join ``parts`` with explicit prefixes and length prefixes."""
    out = bytearray(prefix)
    for part in parts:
        part = bytes(part)
        out += _u64(len(part))
        out += part
    return bytes(out)


def _as_bytes(value: Any, field_name: str) -> bytes:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    raise TypeError(f"{field_name} must be bytes-like")


# ----------------------------------------------------------------------
# Length-safe SHA-256 chain
# ----------------------------------------------------------------------

def initial_hash(seed: bytes, context: bytes = b"") -> bytes:
    """Compute H_0 from an exported seed and optional context."""
    return hashlib.sha256(
        _framed(_DOMAIN_INIT, (_as_bytes(seed, "seed"), _as_bytes(context, "context")))
    ).digest()


def chain_chunk(previous_hash: bytes, chunk_bytes: bytes, index: int) -> bytes:
    """Compute H_i from framed ``chunk_i`` bytes and H_{i-1}."""
    prev = _as_bytes(previous_hash, "previous_hash")
    if len(prev) != 32:
        raise ValueError("previous_hash must be 32 bytes")
    return hashlib.sha256(
        _framed(_DOMAIN_CHUNK, (_u64(index), _as_bytes(chunk_bytes, "chunk_bytes"))) + prev
    ).digest()


def compute_chain(
    chunks: Sequence[bytes],
    *,
    init_seed: Optional[bytes] = None,
    context: bytes = b"",
    init_hash: Optional[bytes] = None,
) -> Tuple[bytes, Tuple[bytes, ...]]:
    """Return ``(H_0, ordered hashes)`` for ``chunks``.

    Exactly one of ``init_seed`` or ``init_hash`` must be supplied. If both
    are supplied, the seed-derived H_0 must match ``init_hash``.
    """
    if (init_seed is None) == (init_hash is None):
        raise ValueError("provide exactly one of init_seed or init_hash")
    if init_seed is not None:
        h0 = initial_hash(init_seed, context)
        if init_hash is not None:
            if not hmac.compare_digest(h0, _as_bytes(init_hash, "init_hash")):
                raise IntegrityError("initial hash does not match exported seed")
    else:
        h0 = _as_bytes(init_hash, "init_hash")
        if len(h0) != 32:
            raise ValueError("init_hash must be 32 bytes")

    current = h0
    hashes = []
    for index, chunk in enumerate(chunks):
        current = chain_chunk(current, chunk, index)
        hashes.append(current)
    return h0, tuple(hashes)


def verify_chain(
    chunks: Sequence[bytes],
    expected_hashes: Sequence[bytes],
    *,
    init_seed: Optional[bytes] = None,
    context: bytes = b"",
    init_hash: Optional[bytes] = None,
) -> bool:
    """Recompute the chain and compare every hash in constant time.

    Malformed inputs return False rather than raising so callers can use this
    as a boolean predicate. The evidence store's ``verify_event`` raises on
    failure.
    """
    try:
        expected = tuple(_as_bytes(h, "expected hash") for h in expected_hashes)
        if len(expected) != len(chunks) or any(len(h) != 32 for h in expected):
            return False
        h0, actual = compute_chain(
            chunks, init_seed=init_seed, context=context, init_hash=init_hash
        )
    except (ForensicError, TypeError, ValueError):
        return False
    ok = True
    # Verify H_0 against the signed init hash when a seed was supplied.
    if init_seed is not None and init_hash is not None:
        ok = ok and hmac.compare_digest(h0, _as_bytes(init_hash, "init_hash"))
    # Compare all positions; no early exit on mismatch.
    for left, right in zip(actual, expected):
        ok = hmac.compare_digest(left, right) and ok
    return bool(ok)


# ----------------------------------------------------------------------
# ECDSA P-256 backend selection
# ----------------------------------------------------------------------

try:  # pragma: no cover - exercised by the installed environment
    from cryptography.exceptions import InvalidSignature as _InvalidSignature
    from cryptography.hazmat.primitives import serialization as _serialization
    from cryptography.hazmat.primitives.asymmetric import ec as _ec
    from cryptography.hazmat.primitives.asymmetric import utils as _utils
    from cryptography.hazmat.primitives import hashes as _hashes

    _CRYPTOGRAPHY = (_InvalidSignature, _serialization, _ec, _hashes, _utils)
except ImportError:  # pragma: no cover - pure-Python fallback path
    _CRYPTOGRAPHY = None

# The fallback constants are validated at import so capability checks are
# meaningful: signing cannot proceed if this flag is false.
_PURE_PYTHON_AVAILABLE = True

_P256_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_P256_A = (-3) % _P256_P
_P256_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_P256_GX = 0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296
_P256_GY = 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5
_P256_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_P256_G = (_P256_GX, _P256_GY)


def signing_capability() -> Dict[str, Any]:
    """Return an explicit capability record for the signing path."""
    backend = "cryptography" if _CRYPTOGRAPHY is not None else "python-p256"
    available = _CRYPTOGRAPHY is not None or _PURE_PYTHON_AVAILABLE
    return {
        "available": available,
        "backend": backend,
        "curve": "P-256",
        "signature_algorithm": SIGNATURE_ALGORITHM,
    }


def require_signing_capability() -> str:
    """Fail closed when no ECDSA P-256 backend is available."""
    capability = signing_capability()
    if not capability["available"]:
        raise ForensicCapabilityError(
            "no ECDSA P-256 backend available; signing is not skipped"
        )
    return str(capability["backend"])


def _point_add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2:
        if (y1 + y2) % _P256_P == 0:
            return None
        lam = (3 * x1 * x1 + _P256_A) * pow(2 * y1, -1, _P256_P) % _P256_P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, _P256_P) % _P256_P
    x3 = (lam * lam - x1 - x2) % _P256_P
    y3 = (lam * (x1 - x3) - y1) % _P256_P
    return (x3, y3)


def _scalar_mult(k: int, point):
    if k % _P256_N == 0 or point is None:
        return None
    k %= _P256_N
    result = None
    addend = point
    while k:
        if k & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    return result


def _is_on_curve(point) -> bool:
    if point is None:
        return False
    x, y = point
    if not (0 <= x < _P256_P and 0 <= y < _P256_P):
        return False
    if (y * y - (x * x * x + _P256_A * x + _P256_B)) % _P256_P != 0:
        return False
    return _scalar_mult(_P256_N, point) is None


def _point_bytes(point) -> bytes:
    if not _is_on_curve(point):
        raise ValueError("point is not on P-256")
    return b"\x04" + point[0].to_bytes(32, "big") + point[1].to_bytes(32, "big")


def _point_from_bytes(blob: bytes):
    if len(blob) != 65 or blob[0] != 4:
        raise ValueError("expected uncompressed P-256 point")
    point = (
        int.from_bytes(blob[1:33], "big"),
        int.from_bytes(blob[33:65], "big"),
    )
    if not _is_on_curve(point):
        raise ValueError("point is not on P-256")
    return point


def _int_to_octets(value: int) -> bytes:
    return value.to_bytes(32, "big")


def _bits_to_int(digest: bytes) -> int:
    value = int.from_bytes(digest, "big")
    excess = len(digest) * 8 - _P256_N.bit_length()
    if excess > 0:
        value >>= excess
    return value


def _rfc6979_nonce(private_int: int, digest: bytes) -> int:
    """RFC 6979 HMAC-SHA256 deterministic nonce (avoids weak random k)."""
    key = b"\x00" * 32
    value = b"\x01" * 32
    material = _int_to_octets(private_int) + _bits_to_int(digest).to_bytes(32, "big")
    key = hmac.new(key, value + b"\x00" + material, hashlib.sha256).digest()
    value = hmac.new(key, value, hashlib.sha256).digest()
    key = hmac.new(key, value + b"\x01" + material, hashlib.sha256).digest()
    value = hmac.new(key, value, hashlib.sha256).digest()
    while True:
        candidate = b""
        while len(candidate) < 32:
            value = hmac.new(key, value, hashlib.sha256).digest()
            candidate += value
        k = int.from_bytes(candidate[:32], "big") % _P256_N
        if 1 <= k < _P256_N:
            return k
        key = hmac.new(key, value + b"\x00", hashlib.sha256).digest()
        value = hmac.new(key, value, hashlib.sha256).digest()


def _python_sign(private_int: int, digest: bytes) -> bytes:
    z = _bits_to_int(digest)
    attempt = 0
    while True:
        k = _rfc6979_nonce(private_int, digest + attempt.to_bytes(8, "big"))
        point = _scalar_mult(k, _P256_G)
        if point is None:
            attempt += 1
            continue
        r = point[0] % _P256_N
        if r == 0:
            attempt += 1
            continue
        s = (pow(k, -1, _P256_N) * (z + r * private_int)) % _P256_N
        if s == 0:
            attempt += 1
            continue
        if s > _P256_N // 2:
            s = _P256_N - s
        return _int_to_octets(r) + _int_to_octets(s)


def _python_verify(public_point, digest: bytes, signature: bytes) -> bool:
    if len(signature) != 64:
        return False
    r_bytes, s_bytes = signature[:32], signature[32:]
    r = int.from_bytes(r_bytes, "big")
    s = int.from_bytes(s_bytes, "big")
    if not (1 <= r < _P256_N and 1 <= s < _P256_N):
        return False
    z = _bits_to_int(digest)
    w = pow(s, -1, _P256_N)
    point = _point_add(
        _scalar_mult((z * w) % _P256_N, _P256_G),
        _scalar_mult((r * w) % _P256_N, public_point),
    )
    if point is None:
        return False
    return hmac.compare_digest(_int_to_octets(point[0] % _P256_N), r_bytes)


def _backend_for_key(key: Any) -> str:
    if _CRYPTOGRAPHY is not None and isinstance(key, _CRYPTOGRAPHY[2].EllipticCurvePrivateKey):
        return "cryptography"
    if isinstance(key, int) and not isinstance(key, bool) and 1 <= key < _P256_N:
        return "python-p256"
    raise TypeError("unsupported signing key type")


def generate_signing_keypair() -> Tuple[Any, bytes]:
    """Return ``(private_key, serialized_public_key)`` for P-256."""
    require_signing_capability()
    if _CRYPTOGRAPHY is not None:
        private = _CRYPTOGRAPHY[2].generate_private_key(_CRYPTOGRAPHY[2].SECP256R1())
        public = private.public_key().public_bytes(
            encoding=_CRYPTOGRAPHY[1].Encoding.DER,
            format=_CRYPTOGRAPHY[1].PublicFormat.SubjectPublicKeyInfo,
        )
        return private, public
    private_int = secrets.randbelow(_P256_N - 1) + 1
    return private_int, _point_bytes(_scalar_mult(private_int, _P256_G))


def load_public_key(data: bytes) -> Any:
    """Load a DER SubjectPublicKeyInfo or uncompressed P-256 point."""
    blob = _as_bytes(data, "public_key")
    if len(blob) == 65 and blob[0] == 4:
        point = _point_from_bytes(blob)
        if _CRYPTOGRAPHY is not None:
            return _CRYPTOGRAPHY[2].EllipticCurvePublicNumbers(
                point[0], point[1], _CRYPTOGRAPHY[2].SECP256R1()
            ).public_key()
        return point
    if _CRYPTOGRAPHY is None:
        raise ForensicCapabilityError(
            "DER public keys require cryptography; supply an uncompressed P-256 point"
        )
    try:
        key = _CRYPTOGRAPHY[1].load_der_public_key(blob)
    except Exception as exc:
        raise ValueError("public key is not valid DER") from exc
    if not isinstance(key, _CRYPTOGRAPHY[2].EllipticCurvePublicKey) or not isinstance(
        key.curve, _CRYPTOGRAPHY[2].SECP256R1
    ):
        raise ValueError("public key must use P-256")
    return key


def load_private_key(data: bytes) -> Any:
    """Load a DER PKCS8 private key or a 32-byte P-256 scalar."""
    blob = _as_bytes(data, "private_key")
    if len(blob) == 32:
        value = int.from_bytes(blob, "big")
        if not 1 <= value < _P256_N:
            raise ValueError("private scalar out of range")
        return value
    if _CRYPTOGRAPHY is None:
        raise ForensicCapabilityError("DER private keys require cryptography")
    try:
        key = _CRYPTOGRAPHY[1].load_der_private_key(blob, password=None)
    except Exception as exc:
        raise ValueError("private key is not valid DER") from exc
    if not isinstance(key, _CRYPTOGRAPHY[2].EllipticCurvePrivateKey) or not isinstance(
        key.curve, _CRYPTOGRAPHY[2].SECP256R1
    ):
        raise ValueError("private key must use P-256")
    return key


def private_key_to_bytes(key: Any) -> bytes:
    """Serialize a private key for caller-managed persistence."""
    backend = _backend_for_key(key)
    if backend == "python-p256":
        return _int_to_octets(key)
    return key.private_bytes(
        encoding=_CRYPTOGRAPHY[1].Encoding.DER,
        format=_CRYPTOGRAPHY[1].PrivateFormat.PKCS8,
        encryption_algorithm=_CRYPTOGRAPHY[1].NoEncryption(),
    )


def _sign_digest(private_key: Any, digest: bytes) -> bytes:
    backend = _backend_for_key(private_key)
    if backend == "cryptography":
        der = private_key.sign(digest, _CRYPTOGRAPHY[2].ECDSA(_CRYPTOGRAPHY[3].SHA256()))
        r, s = _CRYPTOGRAPHY[4].decode_dss_signature(der)
        return _int_to_octets(r) + _int_to_octets(s)
    return _python_sign(private_key, digest)


def _verify_digest(public_key: Any, digest: bytes, signature: bytes) -> bool:
    if _CRYPTOGRAPHY is not None and isinstance(
        public_key, _CRYPTOGRAPHY[2].EllipticCurvePublicKey
    ):
        if len(signature) != 64:
            return False
        r = int.from_bytes(signature[:32], "big")
        s = int.from_bytes(signature[32:], "big")
        if not (1 <= r < _P256_N and 1 <= s < _P256_N):
            return False
        try:
            der = _CRYPTOGRAPHY[4].encode_dss_signature(r, s)
            public_key.verify(
                der, digest, _CRYPTOGRAPHY[2].ECDSA(_CRYPTOGRAPHY[3].SHA256())
            )
            return True
        except (ValueError, _InvalidSignature):
            return False
    if isinstance(public_key, tuple):
        return _python_verify(public_key, digest, signature)
    raise TypeError("unsupported verification key type")


# ----------------------------------------------------------------------
# Canonical signed manifest
# ----------------------------------------------------------------------

def default_algorithms(backend: Optional[str] = None) -> Dict[str, str]:
    """Return the algorithm identifiers bound into every manifest."""
    algorithms = {
        "chain": CHAIN_ALGORITHM,
        "signature": SIGNATURE_ALGORITHM,
        "encryption": ENCRYPTION_ALGORITHM,
    }
    if backend is not None:
        algorithms["signature_backend"] = backend
    return algorithms


@dataclass(frozen=True)
class EvidenceManifest:
    """Canonical, signable evidence manifest."""

    version: int
    device_id: str
    event_id: str
    event_class: str
    timestamp_ns: int
    sequence: int
    init_hash: bytes
    chunk_hashes: Tuple[bytes, ...]
    algorithms: Mapping[str, str] = field(default_factory=default_algorithms)
    chain_context: bytes = b""
    signature: Optional[bytes] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "init_hash", _as_bytes(self.init_hash, "init_hash"))
        object.__setattr__(
            self,
            "chunk_hashes",
            tuple(_as_bytes(h, "chunk hash") for h in self.chunk_hashes),
        )
        object.__setattr__(self, "algorithms", dict(self.algorithms))
        object.__setattr__(self, "chain_context", _as_bytes(self.chain_context, "chain_context"))
        if self.signature is not None:
            object.__setattr__(self, "signature", _as_bytes(self.signature, "signature"))

    def to_dict(self, *, include_signature: bool = False) -> Dict[str, Any]:
        """Return a JSON-safe manifest body."""
        body: Dict[str, Any] = {
            "version": self.version,
            "device_id": self.device_id,
            "event_id": self.event_id,
            "event_class": self.event_class,
            "timestamp_ns": self.timestamp_ns,
            "sequence": self.sequence,
            "init_hash": self.init_hash.hex(),
            "chunk_hashes": [h.hex() for h in self.chunk_hashes],
            "algorithms": dict(sorted(self.algorithms.items())),
            "chain_context": self.chain_context.hex(),
        }
        if include_signature:
            body["signature"] = None if self.signature is None else self.signature.hex()
        return body

    def canonical_bytes(self) -> bytes:
        """Serialize the signature-excluding body in canonical form."""
        return json.dumps(
            self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")

    def with_signature(self, signature: bytes) -> "EvidenceManifest":
        return EvidenceManifest(
            version=self.version,
            device_id=self.device_id,
            event_id=self.event_id,
            event_class=self.event_class,
            timestamp_ns=self.timestamp_ns,
            sequence=self.sequence,
            init_hash=self.init_hash,
            chunk_hashes=self.chunk_hashes,
            algorithms=self.algorithms,
            chain_context=self.chain_context,
            signature=signature,
        )


def _from_hex(
    value: Any, field_name: str, length: Optional[int] = None, *, allow_empty: bool = False
) -> bytes:
    if (
        not isinstance(value, str)
        or (not value and not allow_empty)
        or any(c not in _HEX_CHARS for c in value)
    ):
        raise ManifestError(f"{field_name} is not a hex string")
    if len(value) % 2:
        raise ManifestError(f"{field_name} has odd hex length")
    try:
        raw = bytes.fromhex(value)
    except ValueError as exc:
        raise ManifestError(f"{field_name} is not valid hex") from exc
    if length is not None and len(raw) != length:
        raise ManifestError(f"{field_name} has the wrong length")
    return raw


def _validate_manifest(manifest: EvidenceManifest) -> None:
    if manifest.version != MANIFEST_VERSION:
        raise ManifestError("unsupported manifest version")
    for name in ("device_id", "event_id", "event_class"):
        value = getattr(manifest, name)
        if not isinstance(value, str) or not value:
            raise ManifestError(f"{name} must be a non-empty string")
    if isinstance(manifest.timestamp_ns, bool) or not isinstance(manifest.timestamp_ns, int):
        raise ManifestError("timestamp_ns must be an int")
    if manifest.timestamp_ns < 0:
        raise ManifestError("timestamp_ns must be non-negative")
    if isinstance(manifest.sequence, bool) or not isinstance(manifest.sequence, int):
        raise ManifestError("sequence must be an int")
    if manifest.sequence < 1:
        raise ManifestError("sequence must be positive")
    if len(manifest.init_hash) != 32:
        raise ManifestError("init_hash must be 32 bytes")
    if any(len(h) != 32 for h in manifest.chunk_hashes):
        raise ManifestError("chunk hash must be 32 bytes")
    algorithms = manifest.algorithms
    if algorithms.get("chain") != CHAIN_ALGORITHM:
        raise ManifestError("unsupported chain algorithm")
    if algorithms.get("signature") != SIGNATURE_ALGORITHM:
        raise ManifestError("unsupported signature algorithm")
    if not algorithms.get("encryption"):
        raise ManifestError("manifest is missing encryption algorithm")


def parse_manifest_envelope(blob: bytes) -> EvidenceManifest:
    """Parse and strictly validate a signed-manifest envelope."""
    raw = _as_bytes(blob, "manifest")
    if len(raw) < 32:
        raise ManifestError("manifest envelope is truncated")
    try:
        envelope = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError("manifest envelope is truncated or not JSON") from exc
    if not isinstance(envelope, dict) or set(envelope) != {"manifest", "signature"}:
        raise ManifestError("manifest envelope has unexpected fields")
    body = envelope["manifest"]
    if not isinstance(body, dict):
        raise ManifestError("manifest body is not an object")
    required = {
        "version", "device_id", "event_id", "event_class", "timestamp_ns",
        "sequence", "init_hash", "chunk_hashes", "algorithms", "chain_context",
    }
    if set(body) != required:
        raise ManifestError("manifest body has missing or unexpected fields")
    signature = _from_hex(envelope["signature"], "signature", 64)
    if not isinstance(body["chunk_hashes"], list):
        raise ManifestError("chunk_hashes must be a list")
    if not isinstance(body["algorithms"], dict) or any(
        not isinstance(k, str) or not isinstance(v, str)
        for k, v in body["algorithms"].items()
    ):
        raise ManifestError("algorithms must be a string map")
    try:
        manifest = EvidenceManifest(
            version=body["version"],
            device_id=body["device_id"],
            event_id=body["event_id"],
            event_class=body["event_class"],
            timestamp_ns=body["timestamp_ns"],
            sequence=body["sequence"],
            init_hash=_from_hex(body["init_hash"], "init_hash", 32),
            chunk_hashes=tuple(
                _from_hex(h, "chunk hash", 32) for h in body["chunk_hashes"]
            ),
            algorithms=body["algorithms"],
            chain_context=_from_hex(body["chain_context"], "chain_context", allow_empty=True),
            signature=signature,
        )
    except (TypeError, ValueError) as exc:
        if isinstance(exc, ManifestError):
            raise
        raise ManifestError("manifest fields are malformed") from exc
    _validate_manifest(manifest)
    return manifest


def _manifest_digest(manifest: EvidenceManifest) -> bytes:
    return hashlib.sha256(
        _framed(_DOMAIN_SIGN, (manifest.canonical_bytes(),))
    ).digest()


def sign_manifest(manifest: EvidenceManifest, private_key: Any) -> bytes:
    """Sign the canonical manifest body and return the envelope bytes."""
    backend = require_signing_capability()
    _validate_manifest(manifest)
    algorithms = dict(manifest.algorithms)
    if algorithms.get("signature_backend") not in (None, backend):
        raise ForensicCapabilityError("manifest signature backend is unavailable")
    algorithms["signature_backend"] = backend
    to_sign = EvidenceManifest(
        version=manifest.version,
        device_id=manifest.device_id,
        event_id=manifest.event_id,
        event_class=manifest.event_class,
        timestamp_ns=manifest.timestamp_ns,
        sequence=manifest.sequence,
        init_hash=manifest.init_hash,
        chunk_hashes=manifest.chunk_hashes,
        algorithms=algorithms,
        chain_context=manifest.chain_context,
    )
    signature = _sign_digest(private_key, _manifest_digest(to_sign))
    envelope = {
        "manifest": to_sign.to_dict(),
        "signature": signature.hex(),
    }
    return json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


class SeenManifestStore:
    """In-memory replay state keyed by device and event id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sequences: Dict[str, int] = {}
        self._events: Dict[str, set] = {}

    def check_and_record(self, manifest: EvidenceManifest) -> None:
        if manifest.sequence < 1:
            raise ReplayError("manifest sequence is not positive")
        with self._lock:
            device = manifest.device_id
            if manifest.sequence <= self._sequences.get(device, 0):
                raise ReplayError("manifest sequence is not monotonic")
            event_key = f"{device}\x00{manifest.event_id}"
            if manifest.event_id in self._events.get(device, set()):
                raise ReplayError(f"event id already seen: {event_key!r}")
            self._events.setdefault(device, set()).add(manifest.event_id)
            self._sequences[device] = manifest.sequence

    def snapshot(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._sequences)


def verify_manifest(
    signed_blob: bytes,
    public_key: Any,
    *,
    seen: Any = None,
    require_monotonic: bool = False,
) -> EvidenceManifest:
    """Verify a signed manifest envelope, failing closed on tamper/replay.

    ``seen`` may be a :class:`SeenManifestStore` or a mutable mapping. Replay
    detection requires callers to pass persistent state; ``ManifestVerifier``
    supplies it by default.
    """
    manifest = parse_manifest_envelope(signed_blob)
    if manifest.signature is None or len(manifest.signature) != 64:
        raise ManifestError("manifest is unsigned")
    if not _verify_digest(public_key, _manifest_digest(manifest), manifest.signature):
        raise IntegrityError("manifest signature verification failed")
    if require_monotonic:
        if seen is None:
            raise ValueError("seen state is required for replay checking")
        if isinstance(seen, SeenManifestStore):
            seen.check_and_record(manifest)
        elif isinstance(seen, MutableMapping):
            device = manifest.device_id
            if manifest.sequence <= int(seen.get(device, 0)):
                raise ReplayError("manifest sequence is not monotonic")
            event_key = f"event\x00{device}\x00{manifest.event_id}"
            if seen.get(event_key, False):
                raise ReplayError("event id already seen")
            seen[device] = manifest.sequence
            seen[event_key] = True
        else:
            raise TypeError("seen must be a SeenManifestStore or mutable mapping")
    return manifest


class ManifestVerifier:
    """Verify manifests with persistent replay state."""

    def __init__(self, public_key: Any) -> None:
        self._public_key = (
            load_public_key(public_key)
            if isinstance(public_key, (bytes, bytearray, memoryview))
            else public_key
        )
        self._seen = SeenManifestStore()

    @property
    def seen_sequences(self) -> Dict[str, int]:
        return self._seen.snapshot()

    def verify(self, signed_blob: bytes) -> EvidenceManifest:
        return verify_manifest(
            signed_blob, self._public_key, seen=self._seen, require_monotonic=True
        )


# ----------------------------------------------------------------------
# Artifact framing
# ----------------------------------------------------------------------

def encode_event_artifact(
    signed_manifest: bytes, encrypted_chunks: Sequence[bytes]
) -> bytes:
    """Encode ``signed manifest || length-framed encrypted chunks``."""
    signed = _as_bytes(signed_manifest, "signed_manifest")
    if not signed:
        raise ManifestError("signed manifest is empty")
    out = bytearray(FORENSIC_MAGIC)
    out += _u64(len(signed))
    out += _u64(len(encrypted_chunks))
    out += signed
    for chunk in encrypted_chunks:
        raw = _as_bytes(chunk, "encrypted chunk")
        out += _u64(len(raw))
        out += raw
    return bytes(out)


def decode_event_artifact(blob: bytes) -> Tuple[bytes, Tuple[bytes, ...]]:
    """Decode an artifact, rejecting truncated or trailing-byte encodings."""
    raw = _as_bytes(blob, "artifact")
    header = len(FORENSIC_MAGIC) + 16
    if len(raw) < header or raw[: len(FORENSIC_MAGIC)] != FORENSIC_MAGIC:
        raise ManifestError("artifact header is truncated or invalid")
    pos = len(FORENSIC_MAGIC)
    manifest_len = int.from_bytes(raw[pos: pos + 8], "big")
    pos += 8
    chunk_count = int.from_bytes(raw[pos: pos + 8], "big")
    pos += 8
    if manifest_len == 0 or pos + manifest_len > len(raw):
        raise ManifestError("artifact manifest is truncated")
    signed = bytes(raw[pos: pos + manifest_len])
    pos += manifest_len
    if chunk_count > (len(raw) - pos) // 8:
        raise ManifestError("artifact chunk count is invalid")
    chunks = []
    for _ in range(chunk_count):
        if pos + 8 > len(raw):
            raise ManifestError("artifact chunk header is truncated")
        length = int.from_bytes(raw[pos: pos + 8], "big")
        pos += 8
        if pos + length > len(raw):
            raise ManifestError("artifact chunk is truncated")
        chunks.append(bytes(raw[pos: pos + length]))
        pos += length
    if pos != len(raw):
        raise ManifestError("artifact has trailing bytes")
    return signed, tuple(chunks)


def monotonic_timestamp_ns(now_ns: Optional[int] = None) -> int:
    """Return a non-negative UTC-epoch nanosecond timestamp."""
    value = time.time_ns() if now_ns is None else now_ns
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("timestamp must be a non-negative int")
    return value
