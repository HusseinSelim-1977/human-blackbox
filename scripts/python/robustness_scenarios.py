"""Reconcile operator-supplied robustness captures for four field scenarios.

SUPPLIED-DATA-ONLY: this script never runs an app, a device, a model or a
capture. It consumes synchronized capture manifests that the operator measured,
checks their calibration/provenance metadata, and derives per-scenario rates
from the operator-supplied counters. Every emitted value is labelled as
operator-supplied; a missing calibration, provenance field or counter is
reported as NOT_MEASURED and is never guessed or filled with a default number.

Scenarios: trouser-pocket, <10 lx, 80 dB(A) ambient, soft-surface phone drops.
Run with --manifest-dir DIR (one JSON manifest per scenario) or repeatable
--manifest PATH. Output: scenario_results.csv + reconciliation_summary.txt.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any

NOT_MEASURED = "NOT_MEASURED"
SCHEMA_VERSION = "1.0.0"
SCENARIOS = (
    "trouser_pocket",
    "low_lux_lt_10",
    "ambient_80_dba",
    "soft_surface_drops",
)
SCENARIO_LABELS = {
    "trouser_pocket": "trouser-pocket",
    "low_lux_lt_10": "<10 lx",
    "ambient_80_dba": "80 dB(A) ambient",
    "soft_surface_drops": "soft-surface phone drops",
}
ALIASES = {
    "trouser-pocket": "trouser_pocket",
    "pocket": "trouser_pocket",
    "low_light": "low_lux_lt_10",
    "lt_10_lx": "low_lux_lt_10",
    "10_lx": "low_lux_lt_10",
    "<10_lx": "low_lux_lt_10",
    "low_lux": "low_lux_lt_10",
    "ambient_noise": "ambient_80_dba",
    "80_dba": "ambient_80_dba",
    "loud_ambient": "ambient_80_dba",
    "drops": "soft_surface_drops",
    "soft_surface": "soft_surface_drops",
    "phone_drops": "soft_surface_drops",
}
FABRICATED_TOKENS = (
    "fabricated",
    "invented",
    "hallucinated",
    "made up",
    "made-up",
    "placeholder",
    "dummy",
    "tbd",
    "not measured",
    "not_measured",
    "insert measured value",
    "mock data",
)
CSV_COLUMNS = (
    "scenario",
    "scenario_label",
    "status",
    "manifest",
    "subject_id",
    "session_id",
    "source_label",
    "calibration_status",
    "target_events",
    "detected_targets",
    "true_positives",
    "false_negatives",
    "false_positives",
    "recall",
    "false_alerts_per_hour",
    "stage2_activation_rate",
    "false_alerts_per_100_drops",
    "reasons",
)
DISCLAIMER = (
    "All figures below derive only from operator-supplied manifests; "
    "this script measures nothing."
)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _has_text(value: Any) -> bool:
    return bool(_text(value))


def _first(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None and value != "":
            return value
    return None


def _parse_timestamp(value: Any) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def normalise_scenario(raw: Any) -> str:
    """Map operator scenario naming variants onto the canonical scenario key."""
    token = _text(raw).lower().replace(" ", "_").replace("-", "_").replace("(", "").replace(")", "")
    token = token.replace("dba", "dba").strip("_")
    return ALIASES.get(token, token)


def _contains_fabrication(value: Any) -> bool:
    lowered = json.dumps(value, ensure_ascii=False, default=str).lower()
    return any(token in lowered for token in FABRICATED_TOKENS)


def _validate_provenance(manifest: dict[str, Any], errors: list[str]) -> dict[str, str]:
    subject = manifest.get("subject") if isinstance(manifest.get("subject"), dict) else {}
    session = manifest.get("session") if isinstance(manifest.get("session"), dict) else {}
    subject_id = _text(_first(subject, "subject_id", "id", "participant_id"))
    session_id = _text(_first(session, "session_id", "id"))
    if manifest.get("operator_supplied") is not True:
        errors.append("operator_supplied must be true: captures must be supplied by the operator")
    if not subject_id:
        errors.append("subject.subject_id missing (subject provenance)")
    if not session_id:
        errors.append("session.session_id missing (session provenance)")
    if not _has_text(_first(subject, "consent_record_id", "consent_id", "provenance")):
        errors.append("subject.consent_record_id / provenance missing")
    if _parse_timestamp(_first(session, "started_at_utc", "capture_start_utc")) is None:
        errors.append("session.started_at_utc missing or not ISO-8601 with timezone")
    if not _has_text(_first(session, "sync_reference", "clock_reference")):
        errors.append("session.sync_reference missing (synchronized capture required)")
    offset = _first(session, "max_clock_offset_ms", "clock_offset_ms")
    if not _is_number(offset) or offset < 0:
        errors.append("session.max_clock_offset_ms missing or not a non-negative number")

    captures = manifest.get("captures")
    if not isinstance(captures, list) or not captures:
        errors.append("captures must be a non-empty list of synchronized capture records")
        captures = []
    capture_ids: set[str] = set()
    for index, capture in enumerate(captures):
        if not isinstance(capture, dict):
            errors.append(f"captures[{index}] is not an object")
            continue
        capture_id = _text(_first(capture, "capture_id", "id"))
        if not capture_id:
            errors.append(f"captures[{index}].capture_id missing")
        elif capture_id in capture_ids:
            errors.append(f"duplicate capture_id: {capture_id}")
        else:
            capture_ids.add(capture_id)
        if _parse_timestamp(_first(capture, "timestamp_utc", "started_at_utc")) is None:
            errors.append(f"captures[{index}].timestamp_utc missing or invalid")
        if not _has_text(_first(capture, "modality", "stream")):
            errors.append(f"captures[{index}].modality missing")
        sync_to = _first(capture, "synchronized_to", "sync_reference")
        reference = _first(session, "sync_reference", "clock_reference")
        if not _has_text(sync_to) or (reference and _text(sync_to) != _text(reference)):
            errors.append(f"captures[{index}] is not synchronized to session.sync_reference")
    return {"subject_id": subject_id, "session_id": session_id}


def _check_calibration(scenario: str, manifest: dict[str, Any], errors: list[str]) -> None:
    calibration = manifest.get("calibration")
    if not isinstance(calibration, dict):
        errors.append("calibration object missing: scenario is NOT_MEASURED")
        return

    def instrument(key: str, reading_key: str, extra_check) -> None:
        block = calibration.get(key)
        if not isinstance(block, dict):
            errors.append(f"calibration.{key} missing: NOT_MEASURED")
            return
        for field in ("instrument_id", "calibrated_at_utc", "certificate_id"):
            value = _first(block, field)
            if field.endswith("_utc"):
                if _parse_timestamp(value) is None:
                    errors.append(f"calibration.{key}.{field} missing or invalid")
            elif not _has_text(value):
                errors.append(f"calibration.{key}.{field} missing")
        reading = _first(block, reading_key)
        if not _is_number(reading):
            errors.append(f"calibration.{key}.{reading_key} missing or not numeric")
        elif not extra_check(float(reading)):
            errors.append(f"calibration.{key}.{reading_key} outside the operator-declared scenario condition")

    if scenario == "low_lux_lt_10":
        instrument("lux_meter", "reading_lx", lambda value: value < 10.0)
        target = _first(manifest, "target_lx", "lux_target")
        if not _is_number(target) or float(target) > 10.0:
            errors.append("target_lx missing or inconsistent with the <10 lx condition")
    elif scenario == "ambient_80_dba":
        instrument("spl_meter", "reading_dba", lambda value: value > 0.0)
        target = _first(manifest, "target_dba", "spl_target_dba")
        tolerance = _first(manifest, "tolerance_dba", "spl_tolerance_dba")
        reading = _first(calibration.get("spl_meter"), "reading_dba")
        if not _is_number(target) or not _is_number(tolerance) or tolerance < 0:
            errors.append("target_dba / tolerance_dba must be supplied by the operator")
        elif _is_number(reading) and abs(float(reading) - float(target)) > float(tolerance):
            errors.append("SPL reading is outside the operator-declared 80 dB(A) tolerance")
    elif scenario == "soft_surface_drops":
        drop = calibration.get("drop")
        if not isinstance(drop, dict):
            errors.append("calibration.drop missing: NOT_MEASURED")
            return
        height = _first(drop, "height_m", "drop_height_m")
        if not _is_number(height) or height <= 0:
            errors.append("calibration.drop.height_m missing or not positive")
        if not _has_text(_first(drop, "surface", "surface_type")):
            errors.append("calibration.drop.surface missing (soft surface must be declared)")
        if not _has_text(_first(drop, "surface_evidence", "surface_certificate_id")):
            errors.append("calibration.drop.surface_evidence missing")
        if _parse_timestamp(_first(drop, "measured_at_utc")) is None:
            errors.append("calibration.drop.measured_at_utc missing or invalid")
    elif scenario == "trouser_pocket":
        placement = _first(manifest, "placement", "device_placement")
        if isinstance(placement, dict):
            placement = _first(placement, "location", "description")
        if not _has_text(placement) or "pocket" not in _text(placement).lower():
            errors.append("placement must be supplied and identify the trouser pocket")
        if not _has_text(_first(manifest, "placement_evidence", "placement_confirmed_by")):
            errors.append("placement_evidence / placement_confirmed_by missing")
    else:
        errors.append(f"unknown scenario {scenario!r}: no calibration rule available")


def _compute_metrics(scenario: str, manifest: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    events = manifest.get("events")
    if not isinstance(events, list) or not events:
        errors.append("events must be a non-empty list of operator-labelled trials")
        events = []
    event_ids: set[str] = set()
    targets = detected_targets = true_positives = false_negatives = false_positives = 0
    stage2_invocations = 0
    for index, event in enumerate(events):
        if not isinstance(event, dict):
            errors.append(f"events[{index}] is not an object")
            continue
        event_id = _text(_first(event, "event_id", "id"))
        if not event_id:
            errors.append(f"events[{index}].event_id missing")
        elif event_id in event_ids:
            errors.append(f"duplicate event_id: {event_id}")
        else:
            event_ids.add(event_id)
        capture_ref = _first(event, "capture_id", "source_capture_id")
        captures = manifest.get("captures")
        if isinstance(captures, list) and _has_text(capture_ref):
            known = {
                _text(_first(item, "capture_id", "id"))
                for item in captures
                if isinstance(item, dict)
            }
            if _text(capture_ref) not in known:
                errors.append(f"events[{index}].capture_id {capture_ref!r} is not in captures")
        elif not _has_text(capture_ref):
            errors.append(f"events[{index}].capture_id missing (event not tied to a capture)")
        for field in ("is_target", "detected", "stage2_invoked"):
            value = _first(event, field)
            if not isinstance(value, bool):
                errors.append(f"events[{index}].{field} must be an operator-supplied boolean")
        if any(not isinstance(_first(event, field), bool) for field in ("is_target", "detected", "stage2_invoked")):
            continue
        is_target = _first(event, "is_target")
        detected = _first(event, "detected")
        invoked = _first(event, "stage2_invoked")
        if invoked:
            stage2_invocations += 1
        if is_target:
            targets += 1
            if detected:
                true_positives += 1
                detected_targets += 1
            else:
                false_negatives += 1
        elif detected:
            false_positives += 1

    recall = true_positives / targets if targets else NOT_MEASURED
    if not targets:
        errors.append("no operator-labelled target events; recall is NOT_MEASURED")
    stage2_rate = stage2_invocations / len(events) if events else NOT_MEASURED

    negative = manifest.get("negative_stream")
    negative = negative if isinstance(negative, dict) else {}
    hours = _first(negative, "hours", "duration_h")
    alerts = _first(negative, "false_alerts", "false_alert_count")
    if _is_number(hours) and hours > 0 and _is_number(alerts) and alerts >= 0:
        fpr_per_hour = float(alerts) / float(hours)
    else:
        fpr_per_hour = NOT_MEASURED
        errors.append("negative_stream.hours / false_alerts missing; false-alerts/hour is NOT_MEASURED")

    drops = manifest.get("drops")
    drops = drops if isinstance(drops, dict) else {}
    drop_count = _first(drops, "count", "drop_count")
    drop_alerts = _first(drops, "false_alerts", "false_alert_count")
    if scenario == "soft_surface_drops":
        if _is_number(drop_count) and drop_count > 0 and _is_number(drop_alerts) and drop_alerts >= 0:
            false_alerts_per_100_drops = 100.0 * float(drop_alerts) / float(drop_count)
        else:
            false_alerts_per_100_drops = NOT_MEASURED
            errors.append("drops.count / false_alerts missing; alerts per 100 drops is NOT_MEASURED")
    else:
        false_alerts_per_100_drops = NOT_MEASURED

    return {
        "target_events": targets,
        "detected_targets": detected_targets,
        "true_positives": true_positives,
        "false_negatives": false_negatives,
        "false_positives": false_positives,
        "recall": recall,
        "false_alerts_per_hour": fpr_per_hour,
        "stage2_activation_rate": stage2_rate,
        "false_alerts_per_100_drops": false_alerts_per_100_drops,
    }


def evaluate_manifest(path: Path) -> dict[str, Any]:
    """Validate and score one operator-supplied manifest; never raises on bad input."""
    row: dict[str, Any] = {column: NOT_MEASURED for column in CSV_COLUMNS}
    row["manifest"] = str(path)
    errors: list[str] = []
    manifest: Any = None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"manifest could not be read as JSON: {exc}")
    if not isinstance(manifest, dict):
        errors.append("manifest root must be a JSON object")
        manifest = {}

    scenario = normalise_scenario(_first(manifest, "scenario", "scenario_id", "condition"))
    row["scenario"] = scenario or NOT_MEASURED
    row["scenario_label"] = SCENARIO_LABELS.get(scenario, _text(_first(manifest, "scenario", "condition")) or NOT_MEASURED)
    row["source_label"] = _text(_first(manifest, "source_label")) or NOT_MEASURED
    if scenario not in SCENARIOS:
        errors.append(f"scenario {scenario!r} is not one of {', '.join(SCENARIOS)}")
    if _contains_fabrication(manifest):
        errors.append("manifest declares fabricated / placeholder data; NOT_MEASURED")
    version = _first(manifest, "schema_version")
    if version != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")

    provenance = _validate_provenance(manifest, errors)
    row["subject_id"] = provenance["subject_id"] or NOT_MEASURED
    row["session_id"] = provenance["session_id"] or NOT_MEASURED
    if scenario in SCENARIOS:
        _check_calibration(scenario, manifest, errors)
        if not errors:
            row.update(_compute_metrics(scenario, manifest, errors))

    row["calibration_status"] = NOT_MEASURED if errors else "OPERATOR_SUPPLIED_CALIBRATED"
    row["status"] = NOT_MEASURED if errors else "OPERATOR_SUPPLIED"
    row["reasons"] = "; ".join(errors)
    return row


def _fmt(value: Any) -> str:
    if not _is_number(value):
        return str(value)
    return f"{value:.6f}".rstrip("0").rstrip(".") or "0"


def reconcile(rows: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    seen = {row["scenario"] for row in rows}
    missing = [SCENARIO_LABELS[key] for key in SCENARIOS if key not in seen]
    not_measured = [row for row in rows if row["status"] == NOT_MEASURED]
    sessions = sorted({row["session_id"] for row in rows if row["session_id"] != NOT_MEASURED})
    subjects = sorted({row["subject_id"] for row in rows if row["subject_id"] != NOT_MEASURED})
    all_measured = not missing and not not_measured
    aggregate = {key: sum(int(row[key]) for row in rows) for key in
                 ("true_positives", "false_negatives", "false_positives", "target_events")} if all_measured else {}
    lines = [
        "ROBUSTNESS SCENARIO RECONCILIATION SUMMARY",
        DISCLAIMER,
        f"Scenarios present: {len(seen & set(SCENARIOS))}/{len(SCENARIOS)}",
        f"Missing scenarios: {', '.join(missing) if missing else 'none'}",
        f"Measured scenarios: {len(rows) - len(not_measured)}; {NOT_MEASURED}: {len(not_measured)}",
        f"Sessions: {', '.join(sessions) if sessions else NOT_MEASURED}",
        f"Subjects: {', '.join(subjects) if subjects else NOT_MEASURED}",
        f"Aggregate trial counts: {aggregate if aggregate else NOT_MEASURED}",
    ]
    if not_measured:
        lines.append(f"{NOT_MEASURED} scenarios (no metric inferred):")
        for row in not_measured:
            lines.append(f"  {row['scenario_label']}: {row['reasons'] or 'unspecified validation failure'}")
    else:
        lines.append("All four scenarios have operator-supplied calibration and provenance.")
    lines.append("No app, device, model or capture was run by this script.")
    summary = {
        "scenarios_present": sorted(seen & set(SCENARIOS)),
        "missing_scenarios": missing,
        "not_measured": [row["scenario"] for row in not_measured],
        "all_measured": all_measured,
    }
    return "\n".join(lines) + "\n", summary


def collect_manifests(manifest_dir: Path | None, manifests: list[Path]) -> list[Path]:
    paths = list(manifests)
    if manifest_dir is not None:
        if not manifest_dir.is_dir():
            raise ValueError(f"manifest directory not found: {manifest_dir}")
        paths.extend(sorted(manifest_dir.glob("*.json")))
    if not paths:
        raise ValueError("supply --manifest-dir or at least one --manifest")
    for path in paths:
        if not path.is_file():
            raise ValueError(f"manifest file not found: {path}")
    return paths


def run_analysis(paths: list[Path], output_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [evaluate_manifest(path) for path in paths]
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "scenario_results.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _fmt(row.get(key)) for key in CSV_COLUMNS})
    summary_text, summary = reconcile(rows)
    (output_dir / "reconciliation_summary.txt").write_text(summary_text, encoding="utf-8")
    return rows, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog=DISCLAIMER,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--manifest-dir", type=Path, help="directory of operator-supplied JSON manifests")
    parser.add_argument("--manifest", type=Path, action="append", default=[], help="repeatable manifest path")
    parser.add_argument("--output-dir", type=Path, default=Path("robustness_output"), help="where scenario_results.csv and the reconciliation summary are written")
    args = parser.parse_args(argv)
    try:
        paths = collect_manifests(args.manifest_dir, args.manifest)
        rows, summary = run_analysis(paths, args.output_dir)
    except (ValueError, OSError) as exc:
        raise SystemExit(f"robustness scenario analysis failed: {exc}") from exc
    summary_text, _ = reconcile(rows)
    print(summary_text, end="")
    print(f"Output: {args.output_dir / 'scenario_results.csv'}")
    return 0 if summary["all_measured"] and not summary["missing_scenarios"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
