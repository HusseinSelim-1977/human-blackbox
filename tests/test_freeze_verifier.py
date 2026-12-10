"""Synthetic freeze/verifier tests: no real dataset, model or measurement is used."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "python"))

import freeze_verifier as fv  # noqa: E402
from check_local_models import EXPECTED_ASSETS  # noqa: E402

LABEL_MAP = ROOT / "config" / "evaluation_label_map.json"
PRIMARY = ["Fall", "Vehicular Crash", "Physical Assault", "Normal Daily Activity"]


def _class_map(*, drift: bool = False) -> dict:
    mapping = {
        "FALL": "Fall",
        "PHYSICAL_ASSAULT": "Physical Assault",
        "NORMAL": "Normal Daily Activity",
        "VEHICULAR_CRASH": "Vehicular Crash",
        "SUDDEN_IMPACT": {"primary": None, "status": "requires_operator_adjudication"},
        "MEDICAL_DISTRESS": {"primary": None, "status": "requires_operator_adjudication"},
        "VERBAL_DISTRESS": {"primary": None, "status": "requires_operator_adjudication"},
        "FIRE_OR_SMOKE": {"primary": None, "status": "requires_operator_adjudication"},
        "UNKNOWN": {"primary": None, "status": "abstention"},
    }
    if drift:
        mapping["FALL"] = "Vehicular Crash"
        mapping["VEHICULAR_CRASH"] = "Fall"
    return mapping


def _record(subject: str, label: str) -> dict:
    return {"subject_id": subject, "source_label": label}


def _dataset(tmp_path: Path, **kwargs: bool) -> Path:
    splits = {
        "train": [
            _record("s1", "FALL"),
            _record("s2", "VEHICULAR_CRASH"),
            _record("s3", "PHYSICAL_ASSAULT"),
            _record("s4", "NORMAL"),
        ],
        "val": [_record("v1", "FALL"), _record("v2", "UNKNOWN")],
        "test": [_record("t1", "PHYSICAL_ASSAULT"), _record("t2", "NORMAL")],
    }
    if kwargs.get("overlap"):
        splits["test"][0] = _record("s1", "PHYSICAL_ASSAULT")
    if kwargs.get("unmapped"):
        splits["val"].append(_record("v3", "UNLISTED_EVENT"))
    if kwargs.get("adjudication"):
        splits["val"].append(_record("v4", "MEDICAL_DISTRESS"))
    payload = {
        "license": "cc0-1.0",
        "provenance": {"source": "synthetic test records only"},
        "class_map": _class_map(drift=kwargs.get("drift", False)),
        "splits": splits,
    }
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _model(tmp_path: Path, *, corrupt: bool = False, signed: bool = False, provide_key: bool = False):
    assets_dir = tmp_path / "assets"
    for relative in EXPECTED_ASSETS:
        target = assets_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"synthetic bytes for {relative}\n".encode("utf-8"))
    assets = []
    for relative in EXPECTED_ASSETS:
        payload = (assets_dir / relative).read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if corrupt and relative == EXPECTED_ASSETS[0]:
            digest = "0" * 64
        assets.append({"path": relative, "checksum_sha256": digest})
    manifest = {
        "schema_version": 1,
        "license": "cc0-1.0",
        "provenance": {"source": "synthetic test assets only"},
        "assets": assets,
    }
    key_path = None
    if signed or provide_key:
        cryptography = pytest.importorskip("cryptography")
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        key = cryptography.hazmat.primitives.asymmetric.ec.generate_private_key(ec.SECP256R1())
        key_path = tmp_path / "public.pem"
        key_path.write_bytes(
            key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        if signed:
            for entry in assets:
                payload = (assets_dir / entry["path"]).read_bytes()
                entry["signature"] = key.sign(payload, ec.ECDSA(hashes.SHA256())).hex()
    path = tmp_path / "model.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path, assets_dir, key_path


def _codes(result: dict) -> set[str]:
    return {violation["code"] for violation in result["violations"]}


def test_subject_overlap_is_rejected(tmp_path: Path):
    result = fv.validate_dataset_freeze(_dataset(tmp_path, overlap=True), LABEL_MAP)
    assert "SUBJECT_OVERLAP" in _codes(result)


def test_class_map_drift_is_rejected(tmp_path: Path):
    result = fv.validate_dataset_freeze(_dataset(tmp_path, drift=True), LABEL_MAP)
    assert "CLASS_MAP_DRIFT" in _codes(result)


def test_unmapped_source_label_is_rejected(tmp_path: Path):
    result = fv.validate_dataset_freeze(_dataset(tmp_path, unmapped=True), LABEL_MAP)
    assert "UNMAPPED_LABEL" in _codes(result)


def test_adjudication_pending_label_is_rejected(tmp_path: Path):
    result = fv.validate_dataset_freeze(_dataset(tmp_path, adjudication=True), LABEL_MAP)
    assert "ADJUDICATION_PENDING" in _codes(result)


def test_split_file_bytes_are_hashed(tmp_path: Path):
    manifest = _dataset(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for name, records in data["splits"].items():
        split_file = tmp_path / f"{name}.jsonl"
        split_file.write_text(
            "\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8"
        )
        data["splits"][name] = {"path": split_file.name}
    manifest.write_text(json.dumps(data), encoding="utf-8")
    result = fv.validate_dataset_freeze(manifest, LABEL_MAP)
    assert not result["violations"]
    for name in ("train", "val", "test"):
        expected = hashlib.sha256((tmp_path / f"{name}.jsonl").read_bytes()).hexdigest()
        assert result["split_hashes"][name]["sha256"] == expected


def test_bad_asset_hash_is_rejected(tmp_path: Path):
    manifest, base, _ = _model(tmp_path, corrupt=True)
    result = fv.verify_model_manifest(manifest, asset_base=base)
    assert "ASSET_HASH_MISMATCH" in _codes(result)
    assert result["assets"][0]["hash_status"] == "mismatch"


def test_missing_signature_fails_closed(tmp_path: Path):
    manifest, base, key = _model(tmp_path, provide_key=True)
    result = fv.verify_model_manifest(manifest, asset_base=base, public_key_path=key, require_signature=True)
    assert "SIGNATURE_MISSING" in _codes(result)
    assert result["signature_status"] == "missing"
    missing_key = fv.verify_model_manifest(manifest, asset_base=base, require_signature=True)
    assert "SIGNATURE_KEY_MISSING" in _codes(missing_key)


def test_quantization_status_is_unknown_without_introspection(tmp_path: Path, monkeypatch):
    manifest, base, _ = _model(tmp_path)
    monkeypatch.setattr(fv, "inspect_tflite_dtypes", lambda path: {
        "status": "unknown", "method": "test-stub", "tensor_dtype_counts": {},
        "reason": "no real inspection", "int8_confirmed": False,
    })
    result = fv.verify_model_manifest(manifest, asset_base=base, require_int8=True)
    assert "QUANTIZATION_UNKNOWN" in _codes(result)


def test_freeze_report_passes_with_synthetic_manifests(tmp_path: Path, monkeypatch):
    dataset = _dataset(tmp_path)
    model, base, key = _model(tmp_path, signed=True)
    monkeypatch.setattr(fv, "inspect_tflite_dtypes", lambda path: {
        "status": "int8-confirmed", "method": "test-stub",
        "tensor_dtype_counts": {"INT8": 4}, "reason": "synthetic dtype inspection", "int8_confirmed": True,
    })
    report = fv.build_freeze_report(
        dataset_manifest=dataset, model_manifest=model, label_map=LABEL_MAP,
        asset_base=base, public_key=key, require_signature=True, require_int8=True,
    )
    assert report["status"] == "pass", report["violations"]
    assert report["environment"]["git"]["head"]
    assert report["environment"]["tools"]["python"]["version"]
    assert report["label_map"]["version"]
    reconciliation = report["dataset"]["reconciliation"]
    assert reconciliation["primary_counts"]["Fall"] == 2
    assert reconciliation["abstention_counts"]["UNKNOWN"] == 1
    assert reconciliation["abstention_rate"] == pytest.approx(1 / 8)
    assert all(asset["hash_status"] == "match" for asset in report["models"][0]["assets"])


FREEZE_CLI = ROOT / "scripts" / "python" / "freeze_verifier.py"
TAXONOMY = ROOT / "config" / "taxonomy_mapping.yaml"


def _freeze_fixture(
    tmp_path: Path, *, corrupt: bool = False, missing: bool = False, overlap: bool = False
) -> tuple[Path, Path]:
    assets = tmp_path / "assets"
    (assets / "models").mkdir(parents=True, exist_ok=True)
    model = assets / "models" / "audio.tflite"
    model.write_bytes(b"synthetic not-a-real-tflite payload\n")
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    if corrupt:
        digest = "0" * 64
    files = [{"path": "models/audio.tflite", "sha256": digest}]
    if missing:
        files.append({"path": "models/motion.tflite", "sha256": hashlib.sha256(b"absent").hexdigest()})

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    splits = {
        "train": [{"subject_id": "s1", "label": "FALL"}, {"subject_id": "s2", "label": "NORMAL"}],
        "val": [{"subject_id": "v1", "label": "SUDDEN_IMPACT"}],
        "test": [{"subject_id": "t1", "label": "PHYSICAL_ASSAULT"}],
    }
    if overlap:
        splits["test"][0] = {"subject_id": "s1", "label": "PHYSICAL_ASSAULT"}
    declarations = {}
    for name, records in splits.items():
        split_file = data_dir / f"{name}.jsonl"
        split_file.write_text(
            "\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8"
        )
        declarations[name] = {"path": f"data/{name}.jsonl"}

    manifest = {
        "license": "cc0-1.0",
        "provenance": {"source": "synthetic freeze fixture only"},
        "files": files,
        "splits": declarations,
    }
    path = tmp_path / "freeze_manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path, assets


def _run_freeze(
    manifest: Path, assets: Path, out: Path, class_map: Path | None = None
) -> subprocess.CompletedProcess:
    command = [
        sys.executable,
        str(FREEZE_CLI),
        "--manifest",
        str(manifest),
        "--assets",
        str(assets),
        "--out",
        str(out),
    ]
    if class_map is not None:
        command.extend(["--class-map", str(class_map)])
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)


def test_freeze_valid_record_exits_zero(tmp_path: Path):
    manifest, assets = _freeze_fixture(tmp_path)
    out = tmp_path / "freeze_record.json"
    completed = _run_freeze(manifest, assets, out)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["status"] == "pass", record["violations"]
    assert record["created_utc"].endswith("+00:00")
    assert record["git"]["status"] in {"resolved", "unavailable"}
    assert record["files"]["models/audio.tflite"]["status"] == "match"
    assert record["files"]["models/audio.tflite"]["sha256"] == hashlib.sha256(
        (assets / "models" / "audio.tflite").read_bytes()
    ).hexdigest()
    assert set(record["split_manifest_hashes"]) == {"train", "val", "test"}
    assert all(
        len(entry["sha256"]) == 64 for entry in record["split_manifest_hashes"].values()
    )
    assert len(record["class_map"]["canonical_sha256"]) == 64
    assert "UNKNOWN" in record["class_map"]["source_classes"]
    assert set(record["class_map"]["primary_classes"]) == {
        "fall",
        "vehicular_crash",
        "physical_assault",
        "normal_daily_activity",
    }
    assert record["tflite"]["status"] in {"UNMEASURED", "MEASURED", "PARTIAL"}


def test_freeze_hash_mismatch_exits_nonzero(tmp_path: Path):
    manifest, assets = _freeze_fixture(tmp_path, corrupt=True)
    out = tmp_path / "freeze_record.json"
    completed = _run_freeze(manifest, assets, out)
    assert completed.returncode == 1
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["status"] == "fail"
    assert "ASSET_HASH_MISMATCH" in {item["code"] for item in record["violations"]}
    assert record["files"]["models/audio.tflite"]["status"] == "mismatch"


def test_freeze_missing_asset_exits_nonzero(tmp_path: Path):
    manifest, assets = _freeze_fixture(tmp_path, missing=True)
    out = tmp_path / "freeze_record.json"
    completed = _run_freeze(manifest, assets, out)
    assert completed.returncode == 1
    record = json.loads(out.read_text(encoding="utf-8"))
    assert "ASSET_MISSING" in {item["code"] for item in record["violations"]}


def test_freeze_subject_overlap_reports_offending_ids(tmp_path: Path):
    manifest, assets = _freeze_fixture(tmp_path, overlap=True)
    out = tmp_path / "freeze_record.json"
    completed = _run_freeze(manifest, assets, out)
    assert completed.returncode == 1
    record = json.loads(out.read_text(encoding="utf-8"))
    assert "SUBJECT_OVERLAP" in {item["code"] for item in record["violations"]}
    assert record["subject_disjointness"]["offending_subjects"] == {"s1": ["test", "train"]}
    assert "s1" in completed.stdout


def test_freeze_unmapped_class_exits_nonzero(tmp_path: Path):
    manifest, assets = _freeze_fixture(tmp_path)
    taxonomy = tmp_path / "taxonomy_mapping.yaml"
    taxonomy.write_text(
        TAXONOMY.read_text(encoding="utf-8").replace("  FIRE_OR_SMOKE: abstain\n", ""),
        encoding="utf-8",
    )
    out = tmp_path / "freeze_record.json"
    completed = _run_freeze(manifest, assets, out, class_map=taxonomy)
    assert completed.returncode == 1
    record = json.loads(out.read_text(encoding="utf-8"))
    assert "CLASS_SET_MISMATCH" in {item["code"] for item in record["violations"]}
    missing_entries = [
        item for item in record["violations"] if "FIRE_OR_SMOKE" in item["detail"]
    ]
    assert missing_entries


def test_freeze_tensorflow_absent_is_unmeasured(tmp_path: Path, monkeypatch):
    manifest, assets = _freeze_fixture(tmp_path)

    def unavailable():
        raise ModuleNotFoundError("tensorflow")

    monkeypatch.setattr(fv, "_load_tensorflow", unavailable)
    record = fv.build_freeze_record(manifest, assets, class_map_path=TAXONOMY)
    assert record["status"] == "pass", record["violations"]
    assert record["tflite"] == {
        "status": "UNMEASURED",
        "reason": "tensorflow not installed",
        "assets": {},
    }


def test_cli_writes_report_and_exits_nonzero_on_violation(tmp_path: Path):
    dataset = _dataset(tmp_path, overlap=True)
    output = tmp_path / "freeze_report.json"
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "python" / "freeze_verifier.py"),
         "--dataset-manifest", str(dataset), "--label-map", str(LABEL_MAP), "--output", str(output)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["status"] == "fail"
    assert "SUBJECT_OVERLAP" in _codes(report)
