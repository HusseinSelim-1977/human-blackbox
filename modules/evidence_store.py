"""Encrypted, per-session evidence storage for Human BlackBox.

Raw media is kept on-device (see docs/CONTRACTS.md, Safety Non-Negotiables).
Each session is stored in one file: ``<storage_path>/<session_id>.evidence``.

File layout::

    MAGIC (4) | nonce (16) | HMAC-SHA256 (32) | ciphertext (variable)

The ciphertext is the UTF-8 JSON encoding of the evidence XORed with a
SHA-256-based counter keystream derived from ``encryption_key`` and the
per-save nonce. The HMAC covers MAGIC + nonce + ciphertext and is verified
before any decryption, so tampering raises ``ValueError``.

Tamper-evident chaining: every saved event also carries an
``_evidence_manifest`` with a deterministic per-chunk hash chain. The header
binds the event id, chunk count and created timestamp:

    H_0 = SHA-256(canonical event header)
    H_i = SHA-256(H_{i-1} || chunk_index (8 bytes big-endian) || chunk_bytes)

The manifest stores H_0 (``header_hash``), every H_i (``chunk_hashes``) and
H_n (``chain_head``). ``load`` verifies the chain and fails closed;
``verify_chain(event)`` returns a structured result for callers holding an
event with its manifest. Because the chain is unkeyed it detects naive edits
and cross-event replay, but not an attacker who recomputes the whole chain
and re-authors the HMAC with the device key; the HMAC remains the primary
authenticator.

# ASSUMPTION: stand-in crypto -- production uses platform AES-256-GCM.
# ASSUMPTION: evidence values are JSON-serialisable; anything else is
#             stringified via ``json.dumps(..., default=str)``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
from dataclasses import dataclass

MAGIC = b"HBX1"
_NONCE_LEN = 16
_TAG_LEN = hashlib.sha256().digest_size
_SUFFIX = ".evidence"
_MAX_SESSION_ID = 128
_SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: Reserved key holding the chain manifest inside the encrypted event payload.
MANIFEST_KEY = "_evidence_manifest"
_CHUNK_BUCKETS = ("audio", "motion", "vision")


@dataclass(frozen=True)
class ChainVerification:
    """Structured outcome of :func:`verify_chain`."""

    ok: bool
    first_bad_index: int | None
    reason: str


class LegacyEvidenceError(RuntimeError):
    """Raised when loading evidence that predates the chain manifest.

    Legacy files have no ``_evidence_manifest`` and are unverifiable: there is
    no recorded hash chain to prove their chunks were not altered. Loading
    fails closed rather than returning unverified data.
    """


def _canonical(value) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")


def _event_chunks(event: dict) -> list:
    """Return the event's chunks in deterministic chain order.

    An explicit ``chunks`` list is used verbatim; otherwise the contract
    modality buckets are walked in ``audio``, ``motion``, ``vision`` order.
    """
    explicit = event.get("chunks")
    if isinstance(explicit, list):
        return list(explicit)
    chunks: list = []
    for bucket in _CHUNK_BUCKETS:
        value = event.get(bucket)
        if isinstance(value, list):
            chunks.extend({bucket: item} for item in value)
        elif value is not None:
            chunks.append({bucket: value})
    return chunks


def _header_bytes(event_id: str, index_count: int, created) -> bytes:
    return _canonical(
        {
            "event_id": str(event_id),
            "index_count": index_count,
            "created": created,
        }
    )


def compute_manifest(event: dict, *, event_id=None, created=None) -> dict:
    """Compute the deterministic chain manifest for ``event``."""
    chunks = _event_chunks(event)
    if event_id is None:
        event_id = event.get("event_id", "")
    if created is None:
        created = event.get("created", "")
    header_hash = hashlib.sha256(
        _header_bytes(event_id, len(chunks), created)
    ).digest()
    previous = header_hash
    chunk_hashes = []
    for index, chunk in enumerate(chunks):
        previous = hashlib.sha256(
            previous + index.to_bytes(8, "big") + _canonical(chunk)
        ).digest()
        chunk_hashes.append(previous.hex())
    return {
        "event_id": str(event_id),
        "index_count": len(chunks),
        "created": created,
        "header_hash": header_hash.hex(),
        "chunk_hashes": chunk_hashes,
        "chain_head": previous.hex(),
    }


def chain_event(event: dict, *, event_id=None, created=None) -> dict:
    """Return a shallow copy of ``event`` with its chain manifest attached."""
    if not isinstance(event, dict):
        raise TypeError("event must be a dict")
    chained = dict(event)
    chained[MANIFEST_KEY] = compute_manifest(
        event, event_id=event_id, created=created
    )
    return chained


def verify_chain(event: dict) -> ChainVerification:
    """Recompute the chain and report the first inconsistency.

    Fails closed on a flipped chunk byte, reordering, truncation and replay
    of a chunk from another event id.
    """
    if not isinstance(event, dict):
        return ChainVerification(False, None, "not_an_event")
    manifest = event.get(MANIFEST_KEY)
    if not isinstance(manifest, dict):
        return ChainVerification(False, None, "manifest_missing")
    required = (
        "event_id",
        "index_count",
        "created",
        "header_hash",
        "chunk_hashes",
        "chain_head",
    )
    if any(field not in manifest for field in required):
        return ChainVerification(False, None, "manifest_missing")

    chunks = _event_chunks(event)
    manifest_event_id = str(manifest["event_id"])
    if str(event.get("event_id", manifest_event_id)) != manifest_event_id:
        return ChainVerification(False, 0, "event_id_mismatch")

    expected_count = manifest["index_count"]
    if (
        isinstance(expected_count, bool)
        or not isinstance(expected_count, int)
        or expected_count < 0
    ):
        return ChainVerification(False, None, "manifest_malformed")
    stored_hashes = manifest["chunk_hashes"]
    if not isinstance(stored_hashes, list) or any(
        not isinstance(value, str) for value in stored_hashes
    ):
        return ChainVerification(False, None, "manifest_malformed")

    header_hash = hashlib.sha256(
        _header_bytes(manifest_event_id, expected_count, manifest["created"])
    ).digest()
    if not hmac.compare_digest(header_hash.hex(), str(manifest["header_hash"])):
        return ChainVerification(False, 0, "header_hash_mismatch")

    if expected_count != len(chunks):
        return ChainVerification(
            False, min(expected_count, len(chunks)), "chunk_count_mismatch"
        )
    if len(stored_hashes) != expected_count:
        return ChainVerification(
            False, min(len(stored_hashes), expected_count), "manifest_truncated"
        )

    previous = header_hash
    for index, chunk in enumerate(chunks):
        previous = hashlib.sha256(
            previous + index.to_bytes(8, "big") + _canonical(chunk)
        ).digest()
        if not hmac.compare_digest(previous.hex(), stored_hashes[index]):
            return ChainVerification(False, index, "chunk_hash_mismatch")
    if not hmac.compare_digest(previous.hex(), str(manifest["chain_head"])):
        return ChainVerification(
            False, len(chunks) - 1 if chunks else 0, "chain_head_mismatch"
        )
    return ChainVerification(True, None, "ok")


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    """Expand ``sha256(key + nonce + counter)`` into ``length`` bytes."""
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest()
        counter += 1
    return bytes(out[:length])


def _xor(data: bytes, stream: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(data, stream))


def _validate_session_id(session_id: str) -> str:
    """Reject anything that could escape ``storage_path``."""
    if not isinstance(session_id, str):
        raise ValueError("session_id must be a string")
    if not session_id:
        raise ValueError("session_id must not be empty")
    if len(session_id) > _MAX_SESSION_ID:
        raise ValueError("session_id is longer than 128 characters")
    if ".." in session_id or "/" in session_id or "\\" in session_id:
        raise ValueError(f"unsafe session_id: {session_id!r}")
    if not _SAFE_SESSION_ID.match(session_id):
        raise ValueError(f"unsafe session_id: {session_id!r}")
    return session_id


class EvidenceStore:
    """Store and load encrypted evidence tied to a user session."""

    def __init__(self, storage_path: str, encryption_key: str):
        if not isinstance(storage_path, str) or not storage_path:
            raise ValueError("storage_path must be a non-empty string")
        if not isinstance(encryption_key, str) or not encryption_key:
            raise ValueError("encryption_key must be a non-empty string")
        self._storage_path = os.path.abspath(storage_path)
        self._key = encryption_key.encode("utf-8")
        self._lock = threading.Lock()

    def _path(self, session_id: str) -> str:
        return os.path.join(self._storage_path, _validate_session_id(session_id) + _SUFFIX)

    def save(self, evidence: dict, session_id: str) -> bool:
        """Encrypt and atomically write evidence for ``session_id``."""
        if not isinstance(evidence, dict):
            raise TypeError("evidence must be a dict")
        path = self._path(session_id)

        chained = chain_event(
            evidence,
            event_id=evidence.get("event_id", session_id),
            created=evidence.get("created", ""),
        )
        plaintext = json.dumps(
            chained, sort_keys=True, default=str
        ).encode("utf-8")
        nonce = secrets.token_bytes(_NONCE_LEN)
        ciphertext = _xor(plaintext, _keystream(self._key, nonce, len(plaintext)))
        tag = hmac.new(
            self._key, MAGIC + nonce + ciphertext, hashlib.sha256
        ).digest()
        blob = MAGIC + nonce + tag + ciphertext

        with self._lock:
            os.makedirs(self._storage_path, exist_ok=True)
            tmp = os.path.join(
                self._storage_path,
                f".{secrets.token_hex(8)}.tmp",
            )
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as handle:
                    handle.write(blob)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except FileNotFoundError:
                    pass
                raise
        return True

    def load(self, session_id: str) -> dict:
        """Read, verify and decrypt evidence for ``session_id``.

        Raises ``FileNotFoundError`` when no evidence exists and ``ValueError``
        when the file is malformed or has been tampered with.
        """
        path = self._path(session_id)
        with open(path, "rb") as handle:
            blob = handle.read()

        if len(blob) < len(MAGIC) + _NONCE_LEN + _TAG_LEN:
            raise ValueError("evidence file is truncated")
        if blob[: len(MAGIC)] != MAGIC:
            raise ValueError("evidence file has an invalid magic header")

        offset = len(MAGIC)
        nonce = blob[offset: offset + _NONCE_LEN]
        offset += _NONCE_LEN
        tag = blob[offset: offset + _TAG_LEN]
        offset += _TAG_LEN
        ciphertext = blob[offset:]

        expected = hmac.new(
            self._key, MAGIC + nonce + ciphertext, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(tag, expected):
            raise ValueError("evidence file failed integrity check (tampered)")

        plaintext = _xor(ciphertext, _keystream(self._key, nonce, len(ciphertext)))
        try:
            evidence = json.loads(plaintext.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("evidence payload is not valid JSON") from exc
        if not isinstance(evidence, dict):
            raise ValueError("evidence payload is not a JSON object")
        if MANIFEST_KEY not in evidence:
            raise LegacyEvidenceError(
                "evidence file predates the chain manifest "
                f"({MANIFEST_KEY!r} missing) and is unverifiable; "
                "refusing to load unverified chunks. "
                "If the original chunks are independently trusted, re-derive a "
                "manifest by re-hashing them; otherwise treat this artifact as "
                "orphaned. See docs/EVIDENCE_MIGRATION.md."
            )
        verification = verify_chain(evidence)
        if not verification.ok:
            raise ValueError(
                "evidence chain verification failed: "
                f"{verification.reason} at index {verification.first_bad_index}"
            )
        evidence.pop(MANIFEST_KEY, None)
        return evidence

    def list_sessions(self) -> list[str]:
        """Return the stored session ids in sorted order."""
        try:
            names = os.listdir(self._storage_path)
        except FileNotFoundError:
            return []
        sessions = [
            name[: -len(_SUFFIX)]
            for name in names
            if name.endswith(_SUFFIX) and not name.startswith(".")
        ]
        return sorted(sessions)
