"""Tamper-evident per-chunk hash chaining for the evidence store.

The chain is deterministic and unkeyed:

    H_0 = SHA-256(canonical event header)
    H_i = SHA-256(H_{i-1} || chunk_index (8 bytes big-endian) || chunk_bytes)

The manifest (``MANIFEST_KEY``) carries ``event_id``, ``index_count``,
``created``, ``header_hash`` (H_0), ``chunk_hashes`` ([H_1..H_n]) and
``chain_head`` (H_n).
"""

import hashlib
import hmac
import json
import os
import secrets

import pytest

from modules import evidence_store as es
from modules.evidence_store import (
    MAGIC,
    MANIFEST_KEY,
    ChainVerification,
    EvidenceStore,
    LegacyEvidenceError,
    chain_event,
    verify_chain,
)

KEY = "device-unique-secret-key"


def make_event(event_id="evt-001", created="2026-01-01T00:00:00Z", count=4):
    return {
        "event_id": event_id,
        "created": created,
        "chunks": [
            {"index": i, "modality": "audio", "payload": f"{event_id}-chunk-{i}"}
            for i in range(count)
        ],
    }


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    ).encode("utf-8")


# ------------------------------------------------------------------ clean

def test_clean_event_verifies():
    result = verify_chain(chain_event(make_event()))
    assert isinstance(result, ChainVerification)
    assert result.ok is True
    assert result.first_bad_index is None
    assert result.reason == "ok"


def test_chain_is_deterministic_and_matches_documented_formula():
    first = chain_event(make_event())
    second = chain_event(make_event())
    assert first[MANIFEST_KEY] == second[MANIFEST_KEY]

    event = make_event()
    manifest = first[MANIFEST_KEY]
    header = canonical(
        {
            "event_id": "evt-001",
            "index_count": 4,
            "created": "2026-01-01T00:00:00Z",
        }
    )
    h = hashlib.sha256(header).digest()
    assert manifest["header_hash"] == h.hex()
    expected = []
    for i, chunk in enumerate(event["chunks"]):
        h = hashlib.sha256(h + i.to_bytes(8, "big") + canonical(chunk)).digest()
        expected.append(h.hex())
    assert manifest["chunk_hashes"] == expected
    assert manifest["chain_head"] == h.hex()
    assert manifest["index_count"] == 4


# ------------------------------------------------------- tamper mode 1: bitflip

def test_single_byte_bitflip_in_chunk_fails_at_that_index():
    chained = chain_event(make_event())
    chained["chunks"][1]["payload"] = "evt-001-chunk-X"  # one byte differs
    result = verify_chain(chained)
    assert result.ok is False
    assert result.first_bad_index == 1
    assert result.reason == "chunk_hash_mismatch"


# --------------------------------------------------- tamper mode 2: reordering

def test_chunk_swap_fails_at_first_reordered_index():
    chained = chain_event(make_event())
    chained["chunks"][0], chained["chunks"][2] = (
        chained["chunks"][2],
        chained["chunks"][0],
    )
    result = verify_chain(chained)
    assert result.ok is False
    assert result.first_bad_index == 0
    assert result.reason == "chunk_hash_mismatch"


# ----------------------------------------------------- tamper mode 3: truncation

def test_missing_chunk_is_rejected():
    chained = chain_event(make_event())
    del chained["chunks"][-1]
    result = verify_chain(chained)
    assert result.ok is False
    assert result.first_bad_index == 3
    assert result.reason == "chunk_count_mismatch"


def test_truncated_manifest_hash_list_is_rejected():
    chained = chain_event(make_event())
    chained[MANIFEST_KEY]["chunk_hashes"].pop()
    result = verify_chain(chained)
    assert result.ok is False
    assert result.first_bad_index == 3
    assert result.reason == "manifest_truncated"


# ------------------------------------------- tamper mode 4: cross-event replay

def test_chunk_replayed_from_other_event_is_rejected():
    other = chain_event(make_event(event_id="evt-999", created="2025-06-01T00:00:00Z"))
    chained = chain_event(make_event())
    # Splice in the foreign chunk *and* its matching stored hash.
    chained["chunks"][1] = other["chunks"][1]
    chained[MANIFEST_KEY]["chunk_hashes"][1] = other[MANIFEST_KEY]["chunk_hashes"][1]
    result = verify_chain(chained)
    assert result.ok is False
    assert result.first_bad_index == 1
    assert result.reason == "chunk_hash_mismatch"


def test_manifest_event_id_mismatch_is_rejected():
    other = chain_event(make_event(event_id="evt-999"))
    chained = chain_event(make_event())
    chained[MANIFEST_KEY] = other[MANIFEST_KEY]
    result = verify_chain(chained)
    assert result.ok is False
    assert result.first_bad_index == 0
    assert result.reason == "event_id_mismatch"


# ------------------------------------------------- known failure surface

def test_missing_manifest_fails_closed():
    result = verify_chain(make_event())
    assert result.ok is False
    assert result.first_bad_index is None
    assert result.reason == "manifest_missing"


def test_load_rejects_legacy_event_without_manifest(tmp_path):
    store = EvidenceStore(str(tmp_path / "evidence"), KEY)
    legacy = make_event()  # pre-chain shape: valid payload, no manifest
    _write_forged(store, legacy, "sess-legacy")
    with pytest.raises(LegacyEvidenceError) as excinfo:
        store.load("sess-legacy")
    msg = str(excinfo.value)
    assert "unverifiable" in msg
    assert "orphaned" in msg
    assert "docs/EVIDENCE_MIGRATION.md" in msg


# ------------------------------------------------- store integration

def _write_forged(store, event, session_id):
    """Write ``event`` with a valid HMAC but an attacker-edited chain."""
    os.makedirs(store._storage_path, exist_ok=True)
    plaintext = json.dumps(event, sort_keys=True, default=str).encode("utf-8")
    nonce = secrets.token_bytes(16)
    ciphertext = es._xor(
        plaintext, es._keystream(store._key, nonce, len(plaintext))
    )
    tag = hmac.new(
        store._key, MAGIC + nonce + ciphertext, hashlib.sha256
    ).digest()
    with open(store._path(session_id), "wb") as handle:
        handle.write(MAGIC + nonce + tag + ciphertext)


def test_save_load_roundtrip_preserves_event_and_verifies(tmp_path):
    store = EvidenceStore(str(tmp_path / "evidence"), KEY)
    event = make_event()
    assert store.save(event, "sess-chain") is True
    loaded = store.load("sess-chain")
    assert loaded == event
    assert MANIFEST_KEY not in loaded
    assert verify_chain(chain_event(loaded)).ok is True


def test_load_rejects_chain_broken_but_authentically_written_event(tmp_path):
    store = EvidenceStore(str(tmp_path / "evidence"), KEY)
    chained = chain_event(make_event())
    chained["chunks"][2]["payload"] = "forged"
    _write_forged(store, chained, "sess-forged")
    with pytest.raises(ValueError, match="chain"):
        store.load("sess-forged")


def test_load_returns_original_without_manifest(tmp_path):
    store = EvidenceStore(str(tmp_path / "evidence"), KEY)
    store.save({"audio": {"samples": [1, 2]}}, "sess-plain")
    loaded = store.load("sess-plain")
    assert loaded == {"audio": {"samples": [1, 2]}}
    assert not any(key == MANIFEST_KEY for key in loaded)
