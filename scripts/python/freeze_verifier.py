"""Freeze and verify evaluation artifacts without inventing measured values.

The verifier checks (a) a dataset manifest against the frozen four-class
primary label projection, including split-file hashes and subject
disjointness, (b) model manifests against on-disk asset SHA-256 values,
optional ECDSA P-256 signatures and TFLite tensor dtypes, and (c) writes one
freeze_report.json containing git SHA, tool versions and all hashes.

Absent evidence is recorded explicitly as absent/unknown. Only a real hash,
a real signature verification or a real dtype inspection can produce a
positive status. Every violation makes the CLI exit non-zero.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import csv
import hashlib
import importlib
import importlib.metadata
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SHA256_RE = re.compile(r"(?i)^(?:sha256:)?([0-9a-f]{64})$")
SUBJECT_KEYS = (
    "subject_id",
    "subjectId",
    "subject",
    "participant_id",
    "participantId",
    "participant",
)
LABEL_KEYS = ("source_label", "source_class", "event_type", "label", "class", "category")
PRIMARY_KEYS = ("primary_label", "primary_class", "primary")
LABEL_COUNT_KEYS = ("label_counts", "class_counts", "source_label_counts", "counts")
CLASS_MAP_KEYS = ("class_map", "source_to_primary", "label_map")
FLOAT_DTYPES = frozenset({"FLOAT32", "FLOAT16", "FLOAT64", "FLOAT8"})
QUANTIZED_DTYPES = frozenset({"INT8", "UINT8"})


def _repo_root(script: Path) -> Path:
    return script.resolve().parents[2]


def _violation(code: str, detail: str) -> dict[str, str]:
    return {"code": code, "detail": detail}


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _read_json(path: Path, where: str, violations: list[dict[str, str]]) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        violations.append(_violation("UNREADABLE_JSON", f"{where}: {type(exc).__name__}"))
        return None
    if not isinstance(data, dict):
        violations.append(_violation("INVALID_JSON_SHAPE", f"{where}: expected a JSON object"))
        return None
    return data


def _resolve(root: Path, value: str) -> Path:
    candidate = Path(value)
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


# ---------------------------------------------------------------------------
# Frozen label map
# ---------------------------------------------------------------------------

def load_label_map(path: Path) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    violations: list[dict[str, str]] = []
    data = _read_json(path, "label map", violations)
    if data is None:
        return None, violations
    primary = data.get("primary_classes")
    source_map = data.get("source_to_primary")
    abstention = data.get("abstention_states")
    if (
        not isinstance(primary, list)
        or len(primary) != 4
        or any(not isinstance(item, str) or not item.strip() for item in primary)
        or len(set(primary)) != 4
    ):
        violations.append(_violation("LABEL_MAP_DRIFT", "label map must declare exactly four distinct primary classes"))
    if not isinstance(source_map, dict) or not source_map:
        violations.append(_violation("LABEL_MAP_DRIFT", "label map must declare source_to_primary"))
        source_map = {}
    if not isinstance(abstention, list) or set(abstention) != {"UNKNOWN"}:
        violations.append(_violation("LABEL_MAP_DRIFT", "abstention_states must be exactly ['UNKNOWN']"))
    if data.get("unmapped_policy") != "reject":
        violations.append(_violation("LABEL_MAP_DRIFT", "unmapped_policy must be 'reject'"))
    if not isinstance(data.get("version"), str) or not data["version"].strip():
        violations.append(_violation("LABEL_MAP_DRIFT", "label map needs a version"))
    if not isinstance(data.get("mapping_rationale"), str) or not data["mapping_rationale"].strip():
        violations.append(_violation("LABEL_MAP_DRIFT", "label map needs a mapping_rationale"))
    required_sources = {
        "FALL",
        "SUDDEN_IMPACT",
        "MEDICAL_DISTRESS",
        "VERBAL_DISTRESS",
        "PHYSICAL_ASSAULT",
        "FIRE_OR_SMOKE",
        "NORMAL",
        "UNKNOWN",
    }
    missing_sources = sorted(required_sources - set(source_map))
    if missing_sources:
        violations.append(
            _violation("LABEL_MAP_DRIFT", f"source_to_primary lacks {len(missing_sources)} required source label(s)")
        )
    return data, violations


def map_entry(value: Any) -> dict[str, Any]:
    """Normalise a source_to_primary entry without inferring a missing mapping."""
    if isinstance(value, str):
        return {"primary": value.strip(), "status": "mapped"}
    if isinstance(value, dict):
        primary = value.get("primary")
        return {
            "primary": primary.strip() if isinstance(primary, str) else None,
            "status": str(value.get("status", "mapped")),
        }
    return {"primary": None, "status": "unmapped"}


def primary_for(label: str, label_map: dict[str, Any]) -> tuple[str | None, str]:
    entry = map_entry(label_map.get("source_to_primary", {}).get(label))
    if entry["status"] == "requires_operator_adjudication" or entry["primary"] is None:
        return None, entry["status"] or "unmapped"
    return entry["primary"], entry["status"]


def _canonical_label(value: Any, label_map: dict[str, Any]) -> str | None:
    if not isinstance(value, str):
        return None
    label = value.strip()
    known = set(label_map.get("source_to_primary", {})) | set(label_map.get("primary_classes", []))
    if label in known:
        return label
    upper = label.upper()
    for item in known:
        if item.upper() == upper:
            return item
    return label


# ---------------------------------------------------------------------------
# Dataset manifest freeze
# ---------------------------------------------------------------------------

def _first(record: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in record and record[key] is not None:
            return record[key]
    return None


def _parse_split_file(path: Path, name: str, violations: list[dict[str, str]]) -> list[Any]:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        violations.append(_violation("SPLIT_FILE_UNREADABLE", f"{name}: {type(exc).__name__}"))
        return []
    suffix = path.suffix.lower()
    try:
        if suffix in {".jsonl", ".ndjson"}:
            return [json.loads(line) for line in raw.splitlines() if line.strip()]
        if suffix == ".csv":
            return list(csv.DictReader(raw.splitlines()))
        data = json.loads(raw)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            records = _first(data, ("samples", "records", "rows", "entries"))
            return records if isinstance(records, list) else []
    except (json.JSONDecodeError, csv.Error, UnicodeError) as exc:
        violations.append(_violation("SPLIT_FILE_UNREADABLE", f"{name}: {type(exc).__name__}"))
        return []
    violations.append(_violation("SPLIT_FILE_UNREADABLE", f"{name}: unsupported split file format"))
    return []


def _split_data(
    split: Any, root: Path, name: str, violations: list[dict[str, str]]
) -> tuple[list[Any], dict[str, Any]]:
    """Return records and an explicit hash basis for one split declaration."""
    counts_source: dict[str, Any] = {}
    if isinstance(split, str):
        file_value: Any = split
        records: list[Any] = []
    elif isinstance(split, list):
        file_value = None
        records = split
    elif isinstance(split, dict):
        file_value = _first(split, ("path", "file", "split_file", "filename"))
        inline = _first(split, ("samples", "records", "rows", "entries"))
        records = inline if isinstance(inline, list) else []
        for key in LABEL_COUNT_KEYS:
            if isinstance(split.get(key), dict):
                counts_source = split[key]
                break
    else:
        violations.append(_violation("INVALID_SPLIT", f"{name}: split must be an object, list or path"))
        return [], {"basis": "invalid", "sha256": None}

    if isinstance(file_value, str) and file_value.strip():
        path = _resolve(root, file_value)
        if not path.is_file():
            violations.append(_violation("SPLIT_FILE_MISSING", f"{name}: declared split file is not present"))
            return [], {"basis": "declared file (absent)", "sha256": None}
        records = _parse_split_file(path, name, violations)
        return records, {"basis": "split file bytes", "sha256": _sha256_file(path)}

    basis_payload: Any = records if records else {**counts_source, "split": name}
    return records, {"basis": "manifest declaration (no split file)", "sha256": _sha256_bytes(_canonical(basis_payload))}


def _subject_of(record: Any) -> str | None:
    if isinstance(record, str):
        return record.strip() or None
    if not isinstance(record, dict):
        return None
    value = _first(record, SUBJECT_KEYS)
    if isinstance(value, dict):
        value = _first(value, ("id", "value", "name"))
    if isinstance(value, (str, int)) and str(value).strip():
        return str(value).strip()
    return None


def _labels_of(record: Any, label_map: dict[str, Any]) -> list[str]:
    if not isinstance(record, dict):
        return []
    labels: list[str] = []
    for key in LABEL_KEYS:
        value = _first(record, (key,))
        canonical = _canonical_label(value, label_map)
        if canonical is not None:
            labels.append(canonical)
    primary = _canonical_label(_first(record, PRIMARY_KEYS), label_map)
    if primary in set(label_map.get("primary_classes", [])):
        labels.append(primary)
    if record.get("abstention") is True and not labels:
        labels.extend(label_map.get("abstention_states", []))
    return labels


def _empty_counts(label_map: dict[str, Any]) -> dict[str, int]:
    counts = {label: 0 for label in label_map.get("source_to_primary", {})}
    for primary in label_map.get("primary_classes", []):
        counts.setdefault(primary, 0)
    return counts


def _check_declared_class_map(
    manifest: dict[str, Any], label_map: dict[str, Any], violations: list[dict[str, str]]
) -> dict[str, Any]:
    declared: Any = None
    key_used: str | None = None
    for key in CLASS_MAP_KEYS:
        if key in manifest:
            declared = manifest[key]
            key_used = key
            break
    if declared is None:
        violations.append(_violation("CLASS_MAP_MISSING", "dataset manifest must declare its class map"))
        return {"key": None, "values_checked": 0, "matches_primary_set": False}
    primary_set = set(label_map.get("primary_classes", []))
    if isinstance(declared, (list, tuple, set)):
        values = {str(item) for item in declared}
        matches = values == primary_set
        if not matches:
            violations.append(
                _violation(
                    "CLASS_MAP_DRIFT",
                    f"declared class set differs from frozen primary set (extra={len(values - primary_set)}, missing={len(primary_set - values)})",
                )
            )
        return {"key": key_used, "values_checked": len(values), "matches_primary_set": matches}
    if isinstance(declared, dict):
        seen_primary: set[str] = set()
        for label, value in declared.items():
            entry = map_entry(value)
            primary = entry["primary"]
            if primary is not None:
                if primary not in primary_set:
                    violations.append(_violation("CLASS_MAP_DRIFT", f"class map uses a non-primary label for {str(label)[:40]!r}"))
                else:
                    seen_primary.add(primary)
            frozen = label_map.get("source_to_primary", {}).get(label)
            if frozen is not None:
                frozen_entry = map_entry(frozen)
                if primary is not None and primary != frozen_entry["primary"]:
                    violations.append(_violation("CLASS_MAP_DRIFT", f"class map conflicts with the frozen mapping for {str(label)[:40]!r}"))
                if frozen_entry["status"] == "requires_operator_adjudication" and primary is not None:
                    violations.append(_violation("ADJUDICATION_PENDING", f"adjudication-pending source label mapped to {primary}"))
            elif primary is not None:
                violations.append(_violation("UNMAPPED_LABEL", f"class map adds an unknown source label {str(label)[:40]!r}"))
        return {
            "key": key_used,
            "values_checked": len(declared),
            "matches_primary_set": seen_primary == primary_set,
        }
    violations.append(_violation("CLASS_MAP_DRIFT", "class map must be a list of primary classes or a source-to-primary object"))
    return {"key": key_used, "values_checked": 0, "matches_primary_set": False}


def validate_dataset_freeze(
    path: Path,
    label_map_path: Path | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Strict dataset freeze validation. Returns counts and violations."""
    violations: list[dict[str, str]] = []
    if label_map_path is None:
        label_map_path = _repo_root(Path(__file__)) / "config" / "evaluation_label_map.json"
    label_map, map_violations = load_label_map(label_map_path)
    violations.extend(map_violations)
    result: dict[str, Any] = {
        "manifest_sha256": _sha256_file(path) if path.is_file() else None,
        "label_map_sha256": _sha256_file(label_map_path) if label_map_path.is_file() else None,
        "label_map_version": label_map.get("version") if label_map else None,
        "violations": violations,
    }
    if label_map is None or not path.is_file():
        if not path.is_file():
            violations.append(_violation("DATASET_MANIFEST_MISSING", "dataset manifest is not present"))
        return result

    # Reuse the legacy validator so provenance/licence behaviour stays identical.
    try:
        from dataset_manifest import validate as validate_legacy

        validate_legacy(path)
    except ValueError as exc:
        violations.append(_violation("MANIFEST_INVALID", str(exc)))
    except ModuleNotFoundError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from dataset_manifest import validate as validate_legacy

        try:
            validate_legacy(path)
        except ValueError as exc:
            violations.append(_violation("MANIFEST_INVALID", str(exc)))

    manifest = _read_json(path, "dataset manifest", violations)
    if manifest is None:
        return result
    result["class_map_check"] = _check_declared_class_map(manifest, label_map, violations)

    base = root.resolve() if root else path.parent.resolve()
    splits = manifest.get("splits")
    if not isinstance(splits, dict) or any(name not in splits for name in ("train", "val", "test")):
        violations.append(_violation("SPLITS_INVALID", "manifest must declare train, val and test splits"))
        return result

    source_counts = _empty_counts(label_map)
    primary_counts = {label: 0 for label in label_map.get("primary_classes", [])}
    abstention_states = set(label_map.get("abstention_states", []))
    abstention_counts = {label: 0 for label in sorted(abstention_states)}
    adjudication_counts: dict[str, int] = {}
    unmapped_counts: dict[str, int] = {}
    direct_primary_counts: dict[str, int] = {}
    split_hashes: dict[str, Any] = {}
    subject_owner: dict[str, str] = {}
    overlapping_pairs: set[tuple[str, str]] = set()
    overlapping_subjects = 0

    for name, split in splits.items():
        records, hash_info = _split_data(split, base, str(name), violations)
        split_hashes[str(name)] = hash_info
        subjects: set[str] = set()
        declared_counts: dict[str, int] = {}
        count_source: dict[str, Any] = {}
        if isinstance(split, dict):
            for key in LABEL_COUNT_KEYS:
                if isinstance(split.get(key), dict):
                    count_source = split[key]
                    break
        for label, value in count_source.items():
            canonical = _canonical_label(label, label_map)
            if canonical is None or not isinstance(value, int) or isinstance(value, bool) or value < 0:
                violations.append(_violation("INVALID_LABEL_COUNT", f"{name}: invalid label count declaration"))
                continue
            declared_counts[canonical] = value

        observed: dict[str, int] = {}
        for record in records:
            subject = _subject_of(record)
            if subject is None:
                violations.append(_violation("SUBJECT_MISSING", f"{name}: a record has no subject identifier"))
            else:
                if subject in subject_owner and subject_owner[subject] != name:
                    overlapping_subjects += 1
                    overlapping_pairs.add(tuple(sorted((subject_owner[subject], str(name)))))
                else:
                    subject_owner.setdefault(subject, str(name))
                subjects.add(subject)
            labels = _labels_of(record, label_map)
            if not labels and isinstance(record, dict):
                violations.append(_violation("LABEL_MISSING", f"{name}: a record has no source label"))
            for label in labels:
                observed[label] = observed.get(label, 0) + 1

        if declared_counts and observed and declared_counts != observed:
            violations.append(_violation("LABEL_COUNT_MISMATCH", f"{name}: declared counts disagree with records"))
        if not declared_counts and not observed:
            violations.append(_violation("NO_SOURCE_LABELS", f"{name}: no source labels could be reconciled"))
        if not subjects:
            violations.append(_violation("SUBJECTS_MISSING", f"{name}: subject disjointness cannot be verified"))
        for label, count in (declared_counts or observed).items():
            source_counts[label] = source_counts.get(label, 0) + count
            if label in abstention_states:
                abstention_counts[label] = abstention_counts.get(label, 0) + count
            elif label in set(label_map.get("primary_classes", [])):
                direct_primary_counts[label] = direct_primary_counts.get(label, 0) + count
                primary_counts[label] = primary_counts.get(label, 0) + count
            elif label not in label_map.get("source_to_primary", {}):
                unmapped_counts[label] = unmapped_counts.get(label, 0) + count
            else:
                primary, status = primary_for(label, label_map)
                if primary is None:
                    if status == "requires_operator_adjudication":
                        adjudication_counts[label] = adjudication_counts.get(label, 0) + count
                    else:
                        unmapped_counts[label] = unmapped_counts.get(label, 0) + count
                else:
                    primary_counts[primary] = primary_counts.get(primary, 0) + count

    if overlapping_pairs:
        violations.append(
            _violation(
                "SUBJECT_OVERLAP",
                f"{overlapping_subjects} subject occurrence(s) span {len(overlapping_pairs)} split pair(s)",
            )
        )
    if unverified_labels := sorted(set(unmapped_counts)):
        violations.append(
            _violation("UNMAPPED_LABEL", f"{len(unverified_labels)} source label(s) have no frozen primary mapping")
        )
    if pending := sorted(set(adjudication_counts)):
        violations.append(
            _violation("ADJUDICATION_PENDING", f"{len(pending)} source label(s) require operator adjudication")
        )

    total = sum(source_counts.values())
    result.update(
        {
            "split_hashes": split_hashes,
            "reconciliation": {
                "source_to_primary_counts": source_counts,
                "primary_counts": primary_counts,
                "direct_primary_annotations": direct_primary_counts,
                "abstention_counts": abstention_counts,
                "abstention_rate": (sum(abstention_counts.values()) / total) if total else None,
                "adjudication_required_counts": adjudication_counts,
                "unmapped_counts": unmapped_counts,
                "total_observations": total,
            },
        }
    )
    return result


# ---------------------------------------------------------------------------
# Model manifest freeze
# ---------------------------------------------------------------------------

def _normalise_sha256(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    match = SHA256_RE.match(value.strip())
    return match.group(1).lower() if match else None


def _asset_entries(data: dict[str, Any]) -> tuple[dict[str, str | None], list[dict[str, str | None]]]:
    checksums: dict[str, str | None] = {}
    entries: list[dict[str, str | None]] = []
    raw = data.get("assets", data.get("expected_assets"))
    if isinstance(raw, dict):
        for path, value in raw.items():
            if isinstance(path, str):
                checksums[path] = _normalise_sha256(value)
                entries.append({"path": path, "checksum": checksums[path]})
    elif isinstance(raw, list):
        for value in raw:
            if isinstance(value, str):
                entries.append({"path": value, "checksum": None})
            elif isinstance(value, dict) and isinstance(value.get("path"), str):
                path = value["path"]
                checksum = _normalise_sha256(
                    value.get("checksum_sha256", value.get("sha256", value.get("checksum")))
                )
                nested = value.get("checksums")
                if checksum is None and isinstance(nested, dict):
                    checksum = _normalise_sha256(nested.get(path))
                    if checksum is None and len(nested) == 1:
                        checksum = _normalise_sha256(next(iter(nested.values())))
                checksums[path] = checksum
                entry: dict[str, str | None] = {"path": path, "checksum": checksum}
                signature = value.get("signature", value.get("ecdsa_signature"))
                if isinstance(signature, str):
                    entry["signature"] = signature
                entries.append(entry)
    top = data.get("checksums")
    if isinstance(top, dict):
        for path, value in top.items():
            if isinstance(path, str):
                checksums[path] = _normalise_sha256(value)
    for entry in entries:
        if entry.get("checksum") is None and entry["path"] in checksums:
            entry["checksum"] = checksums[entry["path"]]
    return checksums, entries


def _decode_signature(value: str) -> bytes | None:
    text = value.strip()
    if re.fullmatch(r"(?i)(?:[0-9a-f]{2}){64,}", text):
        try:
            return bytes.fromhex(text)
        except ValueError:
            return None
    try:
        decoded = base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error):
        return None
    return decoded or None


def _signature_object(data: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("signature", "signing"):
        value = data.get(key)
        if isinstance(value, dict):
            return value
    return None


def _public_key_from_pem(raw: bytes) -> Any:
    try:
        from cryptography.exceptions import UnsupportedAlgorithm
        from cryptography.hazmat.primitives.serialization import load_pem_public_key
    except ModuleNotFoundError:
        raise ValueError("cryptography is not installed; ECDSA signature cannot be verified")
    try:
        key = load_pem_public_key(raw)
    except (ValueError, UnsupportedAlgorithm) as exc:
        raise ValueError(f"unreadable PEM public key: {type(exc).__name__}") from exc
    from cryptography.hazmat.primitives.asymmetric import ec

    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("public key is not ECDSA P-256")
    return key


def _verify_ecdsa(key: Any, signature: bytes, payload: bytes, where: str) -> str | None:
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
    except ModuleNotFoundError:
        return f"{where}: cryptography is not installed"
    try:
        key.verify(signature, payload, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        return f"{where}: ECDSA-SHA256 signature is invalid"
    except (TypeError, ValueError) as exc:
        return f"{where}: signature verification error ({type(exc).__name__})"
    return None


def _dtype_name(schema: Any, value: Any) -> str | None:
    enum = getattr(schema, "TensorType", None) or getattr(getattr(schema, "enums", None), "TensorType", None)
    if enum is not None:
        for name in dir(enum):
            if name.isupper() and getattr(enum, name, None) == value:
                return name
    return None


def _dtype_status(counts: dict[str, int], method: str, note: str | None = None) -> dict[str, Any]:
    unknown = sorted(name for name in counts if name not in QUANTIZED_DTYPES | {"INT32"} | FLOAT_DTYPES)
    floats = sorted(name for name in counts if name in FLOAT_DTYPES)
    if unknown:
        status, reason = "unknown", f"unrecognised tensor dtype(s) from {method}"
    elif any(counts.get(name, 0) for name in floats):
        status, reason = "not-int8", f"float tensor(s) present: {', '.join(floats)}"
    elif counts.get("INT8", 0) > 0 or counts.get("UINT8", 0) > 0:
        status, reason = "int8-confirmed", f"tensor dtypes inspected via {method}"
    else:
        status, reason = "not-int8", "no 8-bit integer tensor dtype observed"
    return {
        "status": status,
        "method": method,
        "tensor_dtype_counts": counts,
        "reason": note or reason,
        "int8_confirmed": status == "int8-confirmed",
    }


def inspect_tflite_dtypes(path: Path) -> dict[str, Any]:
    """Inspect real tensor dtypes; never assume INT8 when the schema is absent."""
    try:
        import numpy as np
        import tflite

        interpreter = tflite.Interpreter(model_path=str(path))
        interpreter.allocate_tensors()
        io_indices = {
            detail["index"]
            for detail in interpreter.get_input_details() + interpreter.get_output_details()
        }
        counts: dict[str, int] = {}
        for detail in interpreter.get_tensor_details():
            dtype = np.dtype(detail["dtype"]).name.upper()
            counts[dtype] = counts.get(dtype, 0) + 1
        return _dtype_status(counts, "tflite-interpreter", f"input/output tensors excluded from dtype gate: {len(io_indices)}")
    except (ModuleNotFoundError, TypeError, ValueError, OSError, RuntimeError):
        pass

    try:
        import flatbuffers  # noqa: F401

        schema: Any = None
        module_name: str | None = None
        for candidate in (
            "tflite_support.schema_py_generated",
            "tflite.schema_py_generated",
            "tflite_schema",
            "schema_py_generated",
        ):
            try:
                schema = importlib.import_module(candidate)
                module_name = candidate
                break
            except ModuleNotFoundError:
                continue
        if schema is None:
            return {
                "status": "unknown",
                "method": "unavailable",
                "tensor_dtype_counts": {},
                "reason": "no TFLite interpreter or generated flatbuffer schema is installed",
                "int8_confirmed": False,
            }
        get_model = getattr(schema, "GetModel", None)
        buf = path.read_bytes()
        model = get_model(buf) if callable(get_model) else schema.Model.GetRootAsModel(buf, 0)
        counts = {}
        for subgraph_index in range(model.SubgraphsLength()):
            subgraph = model.Subgraphs(subgraph_index)
            for tensor_index in range(subgraph.TensorsLength()):
                dtype_value = subgraph.Tensors(tensor_index).Type()
                name = _dtype_name(schema, dtype_value)
                if name is None:
                    return {
                        "status": "unknown",
                        "method": f"flatbuffer-schema:{module_name}",
                        "tensor_dtype_counts": {},
                        "reason": "tensor type enum cannot be resolved from the installed schema",
                        "int8_confirmed": False,
                    }
                counts[name] = counts.get(name, 0) + 1
        return _dtype_status(counts, f"flatbuffer-schema:{module_name}")
    except (ModuleNotFoundError, OSError, AttributeError, TypeError, ValueError, RuntimeError) as exc:
        return {
            "status": "unknown",
            "method": "flatbuffer-schema",
            "tensor_dtype_counts": {},
            "reason": f"schema inspection unavailable or failed ({type(exc).__name__})",
            "int8_confirmed": False,
        }


def verify_model_manifest(
    path: Path,
    asset_base: Path | None = None,
    public_key_path: Path | None = None,
    require_signature: bool = False,
    require_int8: bool = False,
) -> dict[str, Any]:
    """Verify model manifest hashes, signatures and observable tensor dtypes."""
    violations: list[dict[str, str]] = []
    data = _read_json(path, "model manifest", violations)
    result: dict[str, Any] = {
        "manifest_sha256": _sha256_file(path) if path.is_file() else None,
        "violations": violations,
        "assets": [],
        "signature_status": "not_checked",
    }
    if data is None:
        return result

    try:
        from model_manifest import validate as validate_legacy

        validate_legacy(path)
    except ValueError as exc:
        violations.append(_violation("MANIFEST_INVALID", str(exc)))
    except ModuleNotFoundError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from model_manifest import validate as validate_legacy

        try:
            validate_legacy(path)
        except ValueError as exc:
            violations.append(_violation("MANIFEST_INVALID", str(exc)))

    root = path.parent.resolve()
    base = (asset_base.resolve() if asset_base else root)
    _, entries = _asset_entries(data)
    if not entries:
        violations.append(_violation("ASSETS_MISSING", "manifest declares no assets"))
    signature_obj = _signature_object(data)
    key_path: str | None = None
    if public_key_path is not None:
        key_path = str(public_key_path)
    elif signature_obj and isinstance(signature_obj.get("public_key"), str):
        key_path = signature_obj["public_key"]
    elif isinstance(data.get("public_key"), str):
        key_path = data["public_key"]

    key: Any = None
    if key_path:
        resolved = _resolve(root, key_path)
        if not resolved.is_file():
            violations.append(_violation("SIGNATURE_KEY_MISSING", "declared public key file is not present"))
        else:
            try:
                key = _public_key_from_pem(resolved.read_bytes())
            except (OSError, ValueError) as exc:
                violations.append(_violation("SIGNATURE_KEY_INVALID", str(exc)))
    elif require_signature:
        violations.append(_violation("SIGNATURE_KEY_MISSING", "signature verification required but no public key supplied"))

    per_asset_signed = False
    for entry in entries:
        relative = entry["path"]
        assert isinstance(relative, str)
        asset_result: dict[str, Any] = {
            "path": relative,
            "sha256_computed": None,
            "sha256_declared": entry.get("checksum"),
            "hash_status": "unverified",
            "signature_status": "not_checked",
            "quantization": {"status": "unknown", "method": "not-inspected", "tensor_dtype_counts": {}},
        }
        asset_path = _resolve(base, relative)
        payload: bytes | None = None
        if not asset_path.is_file():
            violations.append(_violation("ASSET_MISSING", f"asset {relative!r} is not present under the asset base"))
            asset_result["quantization"]["reason"] = "asset file absent"
        else:
            payload = asset_path.read_bytes()
            computed = _sha256_bytes(payload)
            asset_result["sha256_computed"] = computed
            declared = entry.get("checksum")
            if declared is None:
                violations.append(_violation("CHECKSUM_MISSING", f"asset {relative!r} has no declared SHA-256"))
            elif declared != computed:
                violations.append(_violation("ASSET_HASH_MISMATCH", f"asset {relative!r} SHA-256 does not match the manifest"))
                asset_result["hash_status"] = "mismatch"
            else:
                asset_result["hash_status"] = "match"

            inspection = inspect_tflite_dtypes(asset_path)
            asset_result["quantization"] = inspection
            if inspection["status"] == "unknown":
                if require_int8:
                    violations.append(_violation("QUANTIZATION_UNKNOWN", f"asset {relative!r}: INT8 could not be confirmed"))
            elif inspection["status"] != "int8-confirmed" and require_int8:
                violations.append(_violation("QUANTIZATION_NOT_INT8", f"asset {relative!r}: tensor dtypes are not INT8"))

            asset_signature = entry.get("signature")
            if asset_signature:
                per_asset_signed = True
                if key is None:
                    asset_result["signature_status"] = "not_checked"
                else:
                    signature = _decode_signature(asset_signature)
                    if signature is None:
                        violations.append(_violation("SIGNATURE_INVALID_FORMAT", f"asset {relative!r}: signature is not hex/base64"))
                        asset_result["signature_status"] = "invalid"
                    elif error := _verify_ecdsa(key, signature, payload, relative):
                        violations.append(_violation("SIGNATURE_INVALID", error))
                        asset_result["signature_status"] = "invalid"
                    else:
                        asset_result["signature_status"] = "verified"
        result["assets"].append(asset_result)

    if key is not None:
        bundle_signature: str | None = None
        if signature_obj:
            value = signature_obj.get("signature", signature_obj.get("value"))
            if isinstance(value, str):
                bundle_signature = value
        elif isinstance(data.get("signature"), str):
            bundle_signature = data["signature"]
        if bundle_signature:
            payload_path = signature_obj.get("payload") if signature_obj else None
            if isinstance(payload_path, str) and payload_path.strip():
                resolved = _resolve(root, payload_path)
                if not resolved.is_file():
                    violations.append(_violation("SIGNATURE_PAYLOAD_MISSING", "signed payload file is not present"))
                    result["signature_status"] = "invalid"
                else:
                    payload = resolved.read_bytes()
            else:
                unsigned = json.loads(json.dumps(data))
                unsigned.pop("signature", None)
                unsigned.pop("signing", None)
                raw_assets = unsigned.get("assets", unsigned.get("expected_assets"))
                if isinstance(raw_assets, list):
                    for item in raw_assets:
                        if isinstance(item, dict):
                            item.pop("signature", None)
                            item.pop("ecdsa_signature", None)
                payload = _canonical(unsigned)
            signature = _decode_signature(bundle_signature)
            if signature is None:
                violations.append(_violation("SIGNATURE_INVALID_FORMAT", "bundle signature is not hex/base64"))
                result["signature_status"] = "invalid"
            elif error := _verify_ecdsa(key, signature, payload, "bundle signature"):
                violations.append(_violation("SIGNATURE_INVALID", error))
                result["signature_status"] = "invalid"
            else:
                result["signature_status"] = "verified"
        elif not per_asset_signed:
            violations.append(_violation("SIGNATURE_MISSING", "public key supplied but no signature was declared"))
            result["signature_status"] = "missing"

    if per_asset_signed:
        if result["assets"] and all(asset["signature_status"] == "verified" for asset in result["assets"]):
            if result["signature_status"] == "not_checked":
                result["signature_status"] = "verified"
        elif result["signature_status"] == "not_checked":
            result["signature_status"] = "invalid"
    if require_signature and result["signature_status"] != "verified" and not all(
        asset["signature_status"] == "verified" for asset in result["assets"]
    ):
        if not any(v["code"] == "SIGNATURE_MISSING" for v in violations):
            violations.append(_violation("SIGNATURE_MISSING", "required signature was not verified"))
    return result


# ---------------------------------------------------------------------------
# Combined freeze record (dataset + model assets + class taxonomy)
# ---------------------------------------------------------------------------

REPO_EVENT_TYPES: tuple[str, ...] = (
    "FALL",
    "SUDDEN_IMPACT",
    "MEDICAL_DISTRESS",
    "VERBAL_DISTRESS",
    "PHYSICAL_ASSAULT",
    "FIRE_OR_SMOKE",
    "NORMAL",
    "UNKNOWN",
)
PRIMARY_CLASSES: tuple[str, ...] = (
    "fall",
    "vehicular_crash",
    "physical_assault",
    "normal_daily_activity",
)
EVENT_MODELS_PATH = (
    _repo_root(Path(__file__))
    / "core"
    / "src"
    / "main"
    / "kotlin"
    / "com"
    / "humanblackbox"
    / "core"
    / "EventModels.kt"
)
DEFAULT_TAXONOMY_PATH = _repo_root(Path(__file__)) / "config" / "taxonomy_mapping.yaml"
FREEZE_FILE_KEYS = ("files", "assets", "artifacts")


def repository_event_types(path: Path | None = None) -> tuple[str, ...] | None:
    """Return EventType names in declaration order, or None if unreadable."""
    source = path or EVENT_MODELS_PATH
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    match = re.search(r"enum\s+class\s+EventType\s*\{(.*?)\}", text, re.DOTALL)
    if match is None:
        return None
    body = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.DOTALL)
    names = tuple(re.findall(r"\b([A-Z][A-Z0-9_]*)\b", body))
    return names or None


def _yaml_scalar(value: str) -> Any:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1]
    if text in {"null", "~", "None"}:
        return None
    if text.lower() in {"true", "false"}:
        return text.lower() == "true"
    try:
        return int(text)
    except ValueError:
        return text


def _simple_yaml(text: str) -> dict[str, Any]:
    """Parse the flat two-level YAML used by taxonomy_mapping.yaml."""
    data: dict[str, Any] = {}
    section: str | None = None
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if indent == 0:
            key, _, value = stripped.partition(":")
            key = key.strip()
            value = value.strip()
            if value:
                data[key] = _yaml_scalar(value)
                section = None
            else:
                data[key] = []
                section = key
            continue
        if section is None or not isinstance(data.get(section), (list, dict)):
            continue
        if stripped.startswith("-"):
            item = stripped[1:].strip()
            if isinstance(data[section], list):
                data[section].append(_yaml_scalar(item))
            continue
        key, _, value = stripped.partition(":")
        if isinstance(data[section], list):
            data[section] = {}
        data[section][key.strip()] = _yaml_scalar(value.strip())
    return data


def load_taxonomy(path: Path) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """Read a taxonomy mapping without guessing; fall back to a minimal parser."""
    violations: list[dict[str, str]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        violations.append(_violation("TAXONOMY_UNREADABLE", f"{path}: {type(exc).__name__}"))
        return None, violations
    data: Any = None
    try:
        import yaml  # type: ignore[import-not-found]

        data = yaml.safe_load(text)
    except ModuleNotFoundError:
        data = _simple_yaml(text)
    except Exception as exc:  # malformed YAML must fail closed
        violations.append(_violation("TAXONOMY_UNREADABLE", f"{path}: {type(exc).__name__}"))
        return None, violations
    if not isinstance(data, dict):
        violations.append(_violation("TAXONOMY_UNREADABLE", f"{path}: mapping must be a YAML object"))
        return None, violations
    return data, violations


def _valid_taxonomy_entry(value: Any, source: str) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return "entry must be a non-empty string"
    token = value.strip()
    if token == "abstain" or token in PRIMARY_CLASSES:
        return None
    if token.startswith("fold:"):
        target = token[len("fold:") :]
        if target in REPO_EVENT_TYPES and target != source:
            return None
        return "fold target must be a different repository class"
    return "entry must be a primary class, 'abstain' or 'fold:<class>'"


def validate_taxonomy(
    data: dict[str, Any], repo_types: tuple[str, ...] | None, where: str
) -> list[dict[str, str]]:
    """Enforce exactly the repository class set and an explicit projection."""
    violations: list[dict[str, str]] = []
    if repo_types is None:
        violations.append(_violation("EVENT_MODELS_UNREADABLE", "EventModels.kt class set cannot be read"))
        return violations
    primary = data.get("primary_classes")
    if (
        not isinstance(primary, list)
        or len(primary) != len(PRIMARY_CLASSES)
        or set(primary) != set(PRIMARY_CLASSES)
    ):
        violations.append(
            _violation(
                "TAXONOMY_DRIFT",
                f"{where}: primary_classes must be exactly {list(PRIMARY_CLASSES)}",
            )
        )
    source_map = data.get("source_to_primary")
    if not isinstance(source_map, dict):
        violations.append(_violation("TAXONOMY_DRIFT", f"{where}: source_to_primary must be a mapping"))
        return violations
    missing = sorted(set(repo_types) - set(source_map))
    extra = sorted(set(source_map) - set(repo_types))
    if missing or extra:
        violations.append(
            _violation(
                "CLASS_SET_MISMATCH",
                f"{where}: missing={missing}, unexpected={extra}",
            )
        )
    for source, value in source_map.items():
        problem = _valid_taxonomy_entry(value, source)
        if problem is not None:
            violations.append(
                _violation("CLASS_MAP_INVALID_ENTRY", f"{where}: {source!r}: {problem}")
            )
    return violations


def _canonical_class_map(data: dict[str, Any]) -> dict[str, Any]:
    source_map = data.get("source_to_primary")
    return {
        "primary_classes": sorted(data.get("primary_classes", []) or []),
        "source_to_primary": {
            str(key): value for key, value in sorted((source_map or {}).items())
        },
    }


def _validate_embedded_class_map(
    declared: Any,
    taxonomy: dict[str, Any],
    repo_types: tuple[str, ...],
    where: str,
) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    if not isinstance(declared, dict):
        return [_violation("CLASS_MAP_INVALID", f"{where}: class map must be an object")]
    missing = sorted(set(repo_types) - set(declared))
    extra = sorted(set(declared) - set(repo_types))
    if missing or extra:
        violations.append(
            _violation("UNMAPPED_CLASS", f"{where}: unmapped={missing}, unexpected={extra}")
        )
    for source, value in declared.items():
        problem = _valid_taxonomy_entry(value, source)
        if problem is not None:
            violations.append(
                _violation("CLASS_MAP_INVALID_ENTRY", f"{where}: {source!r}: {problem}")
            )
            continue
        frozen = (taxonomy.get("source_to_primary") or {}).get(source)
        if frozen is not None and value != frozen:
            violations.append(
                _violation("CLASS_MAP_DRIFT", f"{where}: {source!r} disagrees with the frozen taxonomy")
            )
    return violations


def _normalise_file_entries(manifest: dict[str, Any], violations: list[dict[str, str]]) -> dict[str, str | None]:
    """Collect declared file paths and checksums, failing closed on omissions."""
    entries: dict[str, str | None] = {}
    for key in FREEZE_FILE_KEYS:
        raw = manifest.get(key)
        if raw is None:
            continue
        if isinstance(raw, dict):
            for path, checksum in raw.items():
                if isinstance(path, str):
                    entries[path] = _normalise_sha256(checksum)
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, str):
                    entries.setdefault(item, None)
                elif isinstance(item, dict) and isinstance(item.get("path"), str):
                    path = item["path"]
                    entries[path] = _normalise_sha256(
                        item.get("sha256", item.get("checksum_sha256", item.get("checksum")))
                    )
    top = manifest.get("checksums")
    if isinstance(top, dict):
        for path, checksum in top.items():
            if isinstance(path, str):
                entries[path] = _normalise_sha256(checksum)
    for path, checksum in entries.items():
        if checksum is None:
            violations.append(_violation("CHECKSUM_MISSING", f"file {path!r} has no declared SHA-256"))
    return entries


def _resolve_referenced(path_value: str, roots: list[Path]) -> Path:
    candidate = Path(path_value)
    if candidate.is_absolute():
        return candidate
    for root in roots:
        resolved = root / candidate
        if resolved.is_file():
            return resolved.resolve()
    return (roots[0] / candidate).resolve()


def _load_tensorflow() -> Any:
    import tensorflow  # type: ignore[import-not-found]

    return tensorflow


def _dtype_of(value: Any) -> str:
    try:
        import numpy as np

        return np.dtype(value).name.upper()
    except (TypeError, ValueError):
        return str(value)


def tflite_section(files: list[tuple[str, Path]], loader: Any = None) -> dict[str, Any]:
    """Report real TFLite tensor dtypes, or an explicit UNMEASURED status."""
    try:
        tensorflow = (loader or _load_tensorflow)()
    except (ImportError, ModuleNotFoundError):
        return {"status": "UNMEASURED", "reason": "tensorflow not installed", "assets": {}}
    except Exception as exc:  # an unimportable runtime is still unmeasured
        return {
            "status": "UNMEASURED",
            "reason": f"tensorflow import failed ({type(exc).__name__})",
            "assets": {},
        }
    tflite_files = [(name, path) for name, path in files if path.suffix.lower() == ".tflite"]
    if not tflite_files:
        return {"status": "MEASURED", "reason": "no .tflite asset declared", "assets": {}}
    assets: dict[str, Any] = {}
    for name, path in tflite_files:
        try:
            interpreter = tensorflow.lite.Interpreter(model_path=str(path))
            interpreter.allocate_tensors()
            inputs = [
                _dtype_of(detail["dtype"]) for detail in interpreter.get_input_details()
            ]
            outputs = [
                _dtype_of(detail["dtype"]) for detail in interpreter.get_output_details()
            ]
            assets[name] = {"status": "MEASURED", "inputs": inputs, "outputs": outputs}
        except Exception as exc:
            assets[name] = {
                "status": "UNMEASURED",
                "reason": f"tensor dtypes unreadable ({type(exc).__name__})",
            }
    overall = "MEASURED" if all(item["status"] == "MEASURED" for item in assets.values()) else "PARTIAL"
    return {"status": overall, "reason": None, "assets": assets}


def _git_sha(root: Path) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {"sha": None, "status": "unavailable"}
    sha = completed.stdout.strip()
    if completed.returncode == 0 and sha:
        return {"sha": sha, "status": "resolved"}
    return {"sha": None, "status": "unavailable"}


def _declared_split_hash(split: Any) -> str | None:
    if isinstance(split, dict):
        for key in ("sha256", "checksum_sha256", "checksum"):
            checksum = _normalise_sha256(split.get(key))
            if checksum is not None:
                return checksum
    return None


def build_freeze_record(
    manifest_path: Path,
    assets_dir: Path,
    class_map_path: Path | None = None,
    git_root: Path | None = None,
) -> dict[str, Any]:
    """Verify hashes, subject disjointness and taxonomy; return a freeze record."""
    violations: list[dict[str, str]] = []
    manifest_root = manifest_path.resolve().parent
    asset_root = assets_dir.resolve()
    manifest = _read_json(manifest_path, "freeze manifest", violations)

    taxonomy_path = class_map_path
    if taxonomy_path is None and isinstance(manifest, dict) and isinstance(manifest.get("class_map_path"), str):
        taxonomy_path = _resolve(manifest_root, manifest["class_map_path"])
    if taxonomy_path is None:
        taxonomy_path = DEFAULT_TAXONOMY_PATH
    taxonomy, taxonomy_violations = load_taxonomy(taxonomy_path)
    violations.extend(taxonomy_violations)
    repo_types = repository_event_types()
    if taxonomy is not None:
        violations.extend(validate_taxonomy(taxonomy, repo_types, "taxonomy"))

    record: dict[str, Any] = {
        "schema_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "status": "fail",
        "manifest": {
            "path": str(manifest_path),
            "sha256": _sha256_file(manifest_path) if manifest_path.is_file() else None,
        },
        "git": _git_sha((git_root or _repo_root(Path(__file__))).resolve()),
        "files": {},
        "split_manifest_hashes": {},
        "subject_disjointness": {"status": "unavailable", "offending_subjects": {}},
        "class_map": {
            "path": str(taxonomy_path),
            "sha256": _sha256_file(taxonomy_path) if taxonomy_path.is_file() else None,
            "canonical_sha256": None,
            "source_classes": list(repo_types or []),
            "primary_classes": [],
        },
        "tflite": {"status": "UNMEASURED", "reason": "tensorflow not installed", "assets": {}},
        "violations": violations,
    }
    if taxonomy is not None:
        record["class_map"]["canonical_sha256"] = _sha256_bytes(
            _canonical(_canonical_class_map(taxonomy))
        )
        record["class_map"]["primary_classes"] = list(taxonomy.get("primary_classes") or [])
    if manifest is None:
        return record

    if isinstance(manifest.get("class_map"), dict) and repo_types is not None:
        violations.extend(
            _validate_embedded_class_map(manifest["class_map"], taxonomy or {}, repo_types, "manifest")
        )

    entries = _normalise_file_entries(manifest, violations)
    verified_files: list[tuple[str, Path]] = []
    for relative, declared in entries.items():
        path = _resolve_referenced(relative, [asset_root, manifest_root])
        info: dict[str, Any] = {
            "sha256": None,
            "declared_sha256": declared,
            "status": "unverified",
        }
        if not path.is_file():
            violations.append(_violation("ASSET_MISSING", f"file {relative!r} is not present"))
            record["files"][relative] = info
            continue
        computed = _sha256_file(path)
        info["sha256"] = computed
        if declared is not None and declared != computed:
            info["status"] = "mismatch"
            violations.append(
                _violation("ASSET_HASH_MISMATCH", f"file {relative!r} SHA-256 does not match the manifest")
            )
        elif declared is not None:
            info["status"] = "match"
        record["files"][relative] = info
        verified_files.append((relative, path))

    splits = manifest.get("splits")
    if not isinstance(splits, dict) or any(name not in splits for name in ("train", "val", "test")):
        violations.append(_violation("SPLITS_INVALID", "manifest must declare train, val and test splits"))
    else:
        owner: dict[str, str] = {}
        offending: dict[str, list[str]] = {}
        missing_subject = False
        for name in ("train", "val", "test"):
            split = splits[name]
            records, hash_info = _split_data(split, manifest_root, name, violations)
            record["split_manifest_hashes"][name] = hash_info
            declared_split = _declared_split_hash(split)
            if declared_split is not None and hash_info.get("sha256") != declared_split:
                violations.append(
                    _violation("SPLIT_HASH_MISMATCH", f"{name}: declared split hash does not match")
                )
            for entry in records:
                subject = _subject_of(entry)
                if subject is None:
                    missing_subject = True
                    continue
                if subject in owner and owner[subject] != name:
                    offending.setdefault(subject, [owner[subject]]).append(name)
                    if name not in offending[subject]:
                        offending[subject].append(name)
                else:
                    owner.setdefault(subject, name)
        if missing_subject:
            violations.append(_violation("SUBJECT_MISSING", "a record has no subject identifier"))
        if offending:
            detail = ", ".join(
                f"{subject} ({'/'.join(sorted(set(names)))})" for subject, names in sorted(offending.items())
            )
            violations.append(_violation("SUBJECT_OVERLAP", f"subjects span multiple splits: {detail}"))
            record["subject_disjointness"] = {
                "status": "fail",
                "offending_subjects": {
                    subject: sorted(set(names)) for subject, names in sorted(offending.items())
                },
            }
        else:
            record["subject_disjointness"] = {"status": "pass", "offending_subjects": {}}

    record["tflite"] = tflite_section(verified_files)
    record["status"] = "fail" if violations else "pass"
    return record


def write_freeze_record(record: dict[str, Any], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Freeze report
# ---------------------------------------------------------------------------

def _tool_versions() -> dict[str, Any]:
    tools: dict[str, Any] = {
        "python": {"version": sys.version.split()[0], "status": "present"},
    }
    for name in ("pytest", "cryptography", "flatbuffers", "tflite", "tflite-support"):
        try:
            tools[name] = {"version": importlib.metadata.version(name), "status": "present"}
        except importlib.metadata.PackageNotFoundError:
            tools[name] = {"version": None, "status": "absent"}
    return tools


def _git_state(root: Path) -> tuple[dict[str, Any], list[dict[str, str]]]:
    violations: list[dict[str, str]] = []
    info: dict[str, Any] = {"root": str(root), "head": None, "status": "unavailable", "working_tree_dirty": None}
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=10, check=False
        )
        if head.returncode == 0 and head.stdout.strip():
            info["head"] = head.stdout.strip()
            info["status"] = "resolved"
        else:
            violations.append(_violation("GIT_SHA_UNAVAILABLE", "git rev-parse HEAD did not return a SHA"))
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, timeout=10, check=False
        )
        if dirty.returncode == 0:
            info["working_tree_dirty"] = bool(dirty.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        violations.append(_violation("GIT_SHA_UNAVAILABLE", "git could not be executed"))
    return info, violations


def build_freeze_report(
    dataset_manifest: Path | None = None,
    model_manifest: Path | None = None,
    label_map: Path | None = None,
    asset_base: Path | None = None,
    public_key: Path | None = None,
    require_signature: bool = False,
    require_int8: bool = False,
    git_root: Path | None = None,
) -> dict[str, Any]:
    root = (git_root or _repo_root(Path(__file__))).resolve()
    git_state, violations = _git_state(root)
    if label_map is None:
        label_map = root / "config" / "evaluation_label_map.json"
    map_data, map_violations = load_label_map(label_map)
    violations.extend(map_violations)

    report: dict[str, Any] = {
        "schema_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "status": "fail",
        "environment": {"git": git_state, "tools": _tool_versions()},
        "label_map": {
            "path": str(label_map),
            "sha256": _sha256_file(label_map) if label_map.is_file() else None,
            "version": map_data.get("version") if map_data else None,
            "primary_classes": map_data.get("primary_classes", []) if map_data else [],
            "abstention_states": map_data.get("abstention_states", []) if map_data else [],
            "unmapped_policy": map_data.get("unmapped_policy") if map_data else None,
        },
        "dataset": None,
        "models": [],
        "violations": violations,
    }
    if dataset_manifest is not None:
        dataset = validate_dataset_freeze(dataset_manifest, label_map, root)
        report["dataset"] = dataset
        violations.extend(dataset["violations"])
    if model_manifest is not None:
        model = verify_model_manifest(
            model_manifest, asset_base=asset_base, public_key_path=public_key,
            require_signature=require_signature, require_int8=require_int8,
        )
        report["models"].append(model)
        violations.extend(model["violations"])
    report["status"] = "fail" if violations else "pass"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset-manifest", type=Path, help="dataset manifest to freeze/verify")
    parser.add_argument("--model-manifest", type=Path, help="model manifest to verify")
    parser.add_argument("--label-map", type=Path, help="frozen label map (default: config/evaluation_label_map.json)")
    parser.add_argument("--asset-base", type=Path, help="directory containing models/ (default: model manifest directory)")
    parser.add_argument("--public-key", type=Path, help="PEM public key for ECDSA P-256 signature verification")
    parser.add_argument("--require-signature", action="store_true", help="fail if a public key or verified signature is absent")
    parser.add_argument("--require-int8", action="store_true", help="fail if INT8 cannot be confirmed from real tensor dtypes")
    parser.add_argument("--git-root", type=Path, help="repository root for git SHA (default: derived from this script)")
    parser.add_argument("--output", type=Path, default=Path("freeze_report.json"), help="freeze report path")
    parser.add_argument("--manifest", type=Path, help="combined freeze manifest (files, splits, class map)")
    parser.add_argument("--assets", type=Path, help="directory containing manifest-referenced assets")
    parser.add_argument("--out", type=Path, help="canonical JSON freeze record to write")
    parser.add_argument("--class-map", type=Path, help="taxonomy mapping (default: config/taxonomy_mapping.yaml)")
    args = parser.parse_args()

    if args.manifest is not None:
        if args.assets is None or args.out is None:
            parser.error("--manifest requires --assets and --out")
        record = build_freeze_record(
            args.manifest,
            args.assets,
            class_map_path=args.class_map,
            git_root=args.git_root,
        )
        try:
            write_freeze_record(record, args.out)
        except OSError as exc:
            print(f"FAIL: cannot write freeze record: {type(exc).__name__}")
            return 1
        print(f"{record['status'].upper()}: freeze record written to {args.out}")
        print(
            f"git_sha={record['git']['sha'] or 'unavailable'} "
            f"files={len(record['files'])} "
            f"tflite={record['tflite']['status']} "
            f"violations={len(record['violations'])}"
        )
        if record["subject_disjointness"]["offending_subjects"]:
            print(
                "offending subjects: "
                + ", ".join(sorted(record["subject_disjointness"]["offending_subjects"]))
            )
        if record["violations"]:
            print(
                "violation codes: "
                + ", ".join(sorted({item["code"] for item in record["violations"]}))
            )
            return 1
        return 0

    if args.dataset_manifest is None and args.model_manifest is None:
        parser.error("provide --manifest, or --dataset-manifest and/or --model-manifest")

    report = build_freeze_report(
        dataset_manifest=args.dataset_manifest,
        model_manifest=args.model_manifest,
        label_map=args.label_map,
        asset_base=args.asset_base,
        public_key=args.public_key,
        require_signature=args.require_signature,
        require_int8=args.require_int8,
        git_root=args.git_root,
    )
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"FAIL: cannot write freeze report: {type(exc).__name__}")
        return 1

    codes = sorted({item["code"] for item in report["violations"]})
    print(f"{report['status'].upper()}: freeze report written to {args.output}")
    print(f"git_sha={report['environment']['git']['head'] or 'unavailable'} violations={len(report['violations'])}")
    if codes:
        print("violation codes: " + ", ".join(codes))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
