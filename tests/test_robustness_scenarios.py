"""Tests for the operator-supplied robustness scenario runner (synthetic inputs).

These fixtures are synthetic test manifests; they are not measurements and the
runner's outputs in these tests are not device results.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "python"))

import robustness_scenarios as rs  # noqa: E402


CAPTURE_IDS = ("cap-1", "cap-2", "cap-3", "cap-4")


def _manifest(scenario: str) -> dict:
    captures = [
        {
            "capture_id": capture_id,
            "timestamp_utc": f"2026-01-02T03:00:0{index}Z",
            "modality": "synchronized_sensor_stream",
            "synchronized_to": "operator-ptp-clock",
        }
        for index, capture_id in enumerate(CAPTURE_IDS)
    ]
    events = [
        {"event_id": "e1", "capture_id": "cap-1", "is_target": True, "detected": True, "stage2_invoked": True},
        {"event_id": "e2", "capture_id": "cap-2", "is_target": True, "detected": False, "stage2_invoked": False},
        {"event_id": "e3", "capture_id": "cap-3", "is_target": False, "detected": True, "stage2_invoked": True},
        {"event_id": "e4", "capture_id": "cap-4", "is_target": False, "detected": False, "stage2_invoked": False},
    ]
    calibration: dict = {}
    extra: dict = {}
    if scenario == "trouser_pocket":
        extra = {"placement": "trouser_pocket", "placement_confirmed_by": "operator-01"}
    elif scenario == "low_lux_lt_10":
        calibration["lux_meter"] = {
            "instrument_id": "LX-7",
            "calibrated_at_utc": "2026-01-01T00:00:00Z",
            "certificate_id": "CERT-LX-7",
            "reading_lx": 4.2,
        }
        extra["target_lx"] = 10
    elif scenario == "ambient_80_dba":
        calibration["spl_meter"] = {
            "instrument_id": "SPL-3",
            "calibrated_at_utc": "2026-01-01T00:00:00Z",
            "certificate_id": "CERT-SPL-3",
            "reading_dba": 80.1,
        }
        extra.update({"target_dba": 80, "tolerance_dba": 1.0})
    elif scenario == "soft_surface_drops":
        calibration["drop"] = {
            "height_m": 1.2,
            "surface": "soft carpet over foam",
            "surface_evidence": "operator-photo-log-4",
            "measured_at_utc": "2026-01-01T00:00:00Z",
        }
        extra["drops"] = {"count": 20, "false_alerts": 1}
    return {
        "schema_version": rs.SCHEMA_VERSION,
        "scenario": scenario,
        "operator_supplied": True,
        "source_label": "synthetic test fixture; operator-supplied schema",
        "subject": {"subject_id": "S-1", "session_id": "SES-1", "consent_record_id": "CONSENT-1"},
        "session": {
            "session_id": "SES-1",
            "started_at_utc": "2026-01-02T03:00:00Z",
            "sync_reference": "operator-ptp-clock",
            "max_clock_offset_ms": 3,
        },
        "captures": captures,
        "calibration": calibration,
        "events": events,
        "negative_stream": {"hours": 2.0, "false_alerts": 2},
        **extra,
    }


def _write_manifolds(tmp_path: Path, mutate=None) -> list[Path]:
    paths = []
    for scenario in rs.SCENARIOS:
        manifest = _manifest(scenario)
        if mutate is not None:
            mutate(manifest, scenario)
        path = tmp_path / f"{scenario}.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        paths.append(path)
    return paths


def test_all_four_scenarios_produce_operator_supplied_metrics(tmp_path: Path) -> None:
    paths = _write_manifolds(tmp_path)
    rows, summary = rs.run_analysis(paths, tmp_path / "out")
    assert summary["all_measured"] is True
    assert summary["missing_scenarios"] == []
    assert {row["scenario"] for row in rows} == set(rs.SCENARIOS)
    drop_row = next(row for row in rows if row["scenario"] == "soft_surface_drops")
    assert drop_row["recall"] == 0.5
    assert drop_row["false_alerts_per_hour"] == 1.0
    assert drop_row["stage2_activation_rate"] == 0.5
    assert drop_row["false_alerts_per_100_drops"] == 5.0
    assert drop_row["status"] == "OPERATOR_SUPPLIED"
    assert all("operator-supplied" in row["source_label"] for row in rows)
    with (tmp_path / "out" / "scenario_results.csv").open(encoding="utf-8", newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 4
    assert "this script measures nothing" in (tmp_path / "out" / "reconciliation_summary.txt").read_text(encoding="utf-8")


def test_non_drop_scenarios_do_not_invent_alerts_per_100_drops(tmp_path: Path) -> None:
    paths = _write_manifolds(tmp_path)
    rows, _ = rs.run_analysis(paths, tmp_path / "out")
    for row in rows:
        if row["scenario"] != "soft_surface_drops":
            assert row["false_alerts_per_100_drops"] == rs.NOT_MEASURED


def test_missing_calibration_is_not_measured(tmp_path: Path) -> None:
    def drop_certificate(manifest: dict, scenario: str) -> None:
        if scenario == "low_lux_lt_10":
            del manifest["calibration"]["lux_meter"]["certificate_id"]

    paths = _write_manifolds(tmp_path, drop_certificate)
    rows, summary = rs.run_analysis(paths, tmp_path / "out")
    row = next(item for item in rows if item["scenario"] == "low_lux_lt_10")
    assert row["status"] == rs.NOT_MEASURED
    assert row["calibration_status"] == rs.NOT_MEASURED
    assert row["recall"] == rs.NOT_MEASURED
    assert row["false_alerts_per_hour"] == rs.NOT_MEASURED
    assert "certificate_id" in row["reasons"]
    assert summary["not_measured"] == ["low_lux_lt_10"]


def test_missing_provenance_and_fabricated_manifest_rejected(tmp_path: Path) -> None:
    def break_provenance(manifest: dict, scenario: str) -> None:
        if scenario == "trouser_pocket":
            del manifest["subject"]["subject_id"]
        if scenario == "ambient_80_dba":
            manifest["source_label"] = "fabricated numbers"

    paths = _write_manifolds(tmp_path, break_provenance)
    rows, _ = rs.run_analysis(paths, tmp_path / "out")
    pocket = next(row for row in rows if row["scenario"] == "trouser_pocket")
    ambient = next(row for row in rows if row["scenario"] == "ambient_80_dba")
    assert "subject_id" in pocket["reasons"]
    assert pocket["status"] == rs.NOT_MEASURED
    assert "fabricated" in ambient["reasons"]
    assert ambient["recall"] == rs.NOT_MEASURED


def test_missing_negative_stream_cannot_claim_fpr(tmp_path: Path) -> None:
    def remove_negative(manifest: dict, scenario: str) -> None:
        if scenario == "soft_surface_drops":
            del manifest["negative_stream"]["hours"]

    paths = _write_manifolds(tmp_path, remove_negative)
    rows, _ = rs.run_analysis(paths, tmp_path / "out")
    row = next(item for item in rows if item["scenario"] == "soft_surface_drops")
    assert row["false_alerts_per_hour"] == rs.NOT_MEASURED
    assert row["recall"] == 0.5


def test_cli_exit_codes_and_scenario_aliases(tmp_path: Path) -> None:
    assert rs.normalise_scenario("<10 lx") == "low_lux_lt_10"
    assert rs.normalise_scenario("trouser-pocket") == "trouser_pocket"
    paths = _write_manifolds(tmp_path)
    assert rs.main(["--manifest-dir", str(tmp_path), "--output-dir", str(tmp_path / "valid")]) == 0

    def break_drop(manifest: dict, scenario: str) -> None:
        if scenario == "soft_surface_drops":
            del manifest["calibration"]["drop"]["surface"]

    broken_dir = tmp_path / "broken"
    broken_dir.mkdir()
    _write_manifolds(broken_dir, break_drop)
    assert rs.main(["--manifest-dir", str(broken_dir), "--output-dir", str(tmp_path / "invalid")]) == 2
    with pytest.raises(SystemExit):
        rs.main(["--output-dir", str(tmp_path / "empty")])
