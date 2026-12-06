"""Summarise an operator-supplied hardware-readiness record, offline.

The input JSON is the only source of information: no device, SDK, adb, Gradle,
model or benchmark is contacted or inferred. Missing keys are printed as
MISSING; explicitly blank/unknown values are printed as UNKNOWN. A supplied
value is echoed as an operator claim, never as a verified device capability or
performance measurement. The overall status is always UNKNOWN because readiness
cannot be established from a JSON record alone.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("target_device", ("target_device", "device_model", "device.model", "device")),
    ("android_version", ("android_version", "os_version", "environment.os_version", "os")),
    ("sdk_level", ("sdk_level", "api_level", "environment.sdk_level")),
    ("abi", ("abi", "cpu_abi", "environment.abi")),
    ("ram_mb", ("ram_mb", "total_ram_mb", "device.ram_mb")),
    ("free_storage_mb", ("free_storage_mb", "storage_free_mb", "device.free_storage_mb")),
    ("android_sdk", ("android_sdk", "android_sdk_path", "toolchain.android_sdk")),
    ("gradle", ("gradle", "gradle_version", "toolchain.gradle")),
    ("java_toolchain", ("java_toolchain", "jdk_version", "toolchain.java")),
    ("adb_device", ("adb_device", "device_id", "device.adb_id")),
    ("model_assets_verified", ("model_assets_verified", "model_manifest_valid", "assets_verified")),
    ("checksums", ("model_checksums", "checksums", "model_manifest.checksums")),
    ("dataset_manifest", ("dataset_manifest", "dataset_manifest_hash", "dataset.manifest")),
    ("measurements", ("measurements", "benchmark_measurements", "supplied_measurements", "benchmark.source")),
    ("measurement_provenance", ("measurement_provenance", "provenance", "benchmark.provenance", "source_label")),
    ("recorded_at", ("recorded_at", "date", "timestamp", "captured_at")),
)

UNKNOWN_TOKENS = frozenset(
    {
        "",
        "-",
        "unknown",
        "tbd",
        "n/a",
        "na",
        "none",
        "null",
        "not supplied",
        "not provided",
        "not available",
    }
)

TEMPLATE: dict[str, Any] = {
    "target_device": None,
    "android_version": None,
    "sdk_level": None,
    "abi": None,
    "ram_mb": None,
    "free_storage_mb": None,
    "android_sdk": None,
    "gradle": None,
    "java_toolchain": None,
    "adb_device": None,
    "model_assets_verified": None,
    "checksums": None,
    "dataset_manifest": None,
    "measurements": None,
    "measurement_provenance": None,
    "recorded_at": None,
}


def _lookup(payload: dict[str, Any], aliases: tuple[str, ...]) -> tuple[bool, Any]:
    scopes: list[dict[str, Any]] = []
    supplied_fields = payload.get("fields")
    if isinstance(supplied_fields, dict):
        scopes.append(supplied_fields)
    scopes.append(payload)

    for scope in scopes:
        for alias in aliases:
            current: Any = scope
            for part in alias.split("."):
                if not isinstance(current, dict) or part not in current:
                    break
                current = current[part]
            else:
                return True, current
    return False, None


def _status(found: bool, value: Any) -> str:
    if not found:
        return "MISSING"
    if value is None:
        return "UNKNOWN"
    if isinstance(value, str) and value.strip().lower() in UNKNOWN_TOKENS:
        return "UNKNOWN"
    if isinstance(value, (dict, list, tuple)) and not value:
        return "UNKNOWN"
    return "SUPPLIED"


def _display(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (dict, list, tuple)):
        return f"{type(value).__name__} supplied (contents not verified)"
    return str(value)


def summarize(payload: Any) -> dict[str, Any]:
    """Build a status-only readiness summary from an operator-supplied JSON object."""
    if not isinstance(payload, dict):
        raise ValueError("readiness JSON must contain an object at the top level")

    fields: dict[str, dict[str, str]] = {}
    for name, aliases in FIELDS:
        found, value = _lookup(payload, aliases)
        status = _status(found, value)
        fields[name] = {
            "status": status,
            "value": _display(value) if status == "SUPPLIED" else "not supplied",
        }

    return {
        "source_kind": "operator-supplied JSON only",
        "overall": "UNKNOWN",
        "overall_note": (
            "Readiness and performance cannot be established offline from a JSON record."
        ),
        "device_access": False,
        "benchmark_performed": False,
        "model_inference_performed": False,
        "fields": fields,
    }


def _load(path: Path) -> Any:
    if str(path) == "-":
        return json.load(sys.stdin)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"{path}: cannot read input: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog=(
            "MISSING means the key is absent; UNKNOWN means it was supplied as "
            "blank/unknown. A SUPPLIED value is an operator claim, not a detected "
            "capability or a measured result. No gate or readiness PASS is asserted."
        ),
    )
    parser.add_argument(
        "input",
        type=Path,
        nargs="?",
        help="operator-supplied JSON file, or - for stdin (no probing or defaults)",
    )
    parser.add_argument(
        "--template",
        action="store_true",
        help="print a JSON input template with null (UNKNOWN) placeholders",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="human-readable summary or JSON record (default: text)",
    )
    args = parser.parse_args()

    if args.template:
        print(json.dumps(TEMPLATE, indent=2))
        return 0
    if args.input is None:
        parser.error("provide an operator-supplied JSON file, - for stdin, or --template")

    try:
        report = summarize(_load(args.input))
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"INVALID: {exc}")
        return 1

    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        label = "-" if str(args.input) == "-" else args.input.name
        print("Hardware readiness summary (operator-supplied JSON only; no device access)")
        print(f"Input: {label}")
        for name, field in report["fields"].items():
            detail = f" ({field['value']})" if field["status"] == "SUPPLIED" else ""
            print(f"  {field['status']:<7} {name}{detail}")
        print(f"OVERALL: {report['overall']} - {report['overall_note']}")
        print(
            "No device, SDK, adb, build, benchmark, model inference or "
            "performance estimate was performed."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
