"""Guards for the dataset plan catalogue and manifest licence enforcement.

The catalogue encodes a *plan*, not measured data: every row must stay
``license_verified=False`` and the manifest validator must reject claims that a
research-only or agreement-gated licence does not grant.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "python"))

import dataset_catalog as catalog  # noqa: E402
import dataset_manifest as manifest  # noqa: E402
import licensing  # noqa: E402


def _write(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _base(**overrides) -> dict:
    payload = {
        "license": "cc-by-4.0",
        "provenance": {"source": "operator record"},
        "splits": {"train": 1, "val": 1, "test": 1},
    }
    payload.update(overrides)
    return payload


def test_catalogue_is_consistent_and_complete():
    assert catalog.validate_catalog() == []
    assert len(catalog.DATASETS) >= 45
    assert len(catalog.BY_ID) == len(catalog.DATASETS)


def test_every_missing_modality_is_represented():
    info = catalog.summary()
    for modality in catalog.MODALITIES:
        assert info["by_modality"][modality] > 0, f"no plan entry for {modality}"


def test_plan_entries_never_claim_verified_licences():
    assert catalog.summary()["license_verified"] == 0
    for entry in catalog.DATASETS:
        assert entry["license_verified"] is False
        assert entry["source"] == catalog.SOURCE


def test_request_and_link_datasets_forbid_redistribution():
    for entry in catalog.DATASETS:
        if entry["access"] in ("request", "links"):
            licence = licensing.canonical(entry["license"])
            assert licence.redistribution == "prohibited", entry["id"]


def test_manifest_accepts_noncommercial_licence_without_extra_claims(tmp_path):
    path = _write(tmp_path, _base(license="cc-by-nc-4.0"))
    data = manifest.validate(path)
    assert data["license"] == "cc-by-nc-4.0"


def test_manifest_rejects_commercial_claim_under_noncommercial_licence(tmp_path):
    path = _write(tmp_path, _base(license="cc-by-nc-4.0", commercial_use=True))
    with pytest.raises(ValueError, match="prohibits commercial use"):
        manifest.validate(path)


def test_manifest_rejects_unrestricted_redistribution_for_research_only(tmp_path):
    path = _write(tmp_path, _base(license="research-only", redistribution="allowed"))
    with pytest.raises(ValueError, match="does not allow unrestricted redistribution"):
        manifest.validate(path)


def test_request_only_requires_signed_agreement(tmp_path):
    path = _write(tmp_path, _base(license="request-only"))
    with pytest.raises(ValueError, match="requires a signed agreement"):
        manifest.validate(path)


def test_request_only_with_agreement_and_known_dataset_id_passes(tmp_path):
    path = _write(
        tmp_path,
        _base(
            license="request-only",
            agreement_signed=True,
            dataset_id="ntu-rgbd-120",
            provenance_class="REAL",
        ),
    )
    assert manifest.validate(path)["dataset_id"] == "ntu-rgbd-120"


def test_unknown_dataset_id_is_rejected(tmp_path):
    path = _write(tmp_path, _base(dataset_id="definitely-not-a-dataset"))
    with pytest.raises(ValueError, match="unknown dataset id"):
        manifest.validate(path)


def test_unknown_provenance_class_is_rejected(tmp_path):
    path = _write(tmp_path, _base(provenance_class="GUESSED"))
    with pytest.raises(ValueError, match="provenance_class"):
        manifest.validate(path)


def test_unknown_licence_is_still_rejected(tmp_path):
    path = _write(tmp_path, _base(license="proprietary-handwave"))
    with pytest.raises(ValueError, match="unknown license"):
        manifest.validate(path)


def test_catalogue_cli_check_passes():
    assert catalog.main(["--check"]) == 0
