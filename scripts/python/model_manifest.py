"""Validate operator-supplied TFLite asset manifest metadata, offline.

The manifest must declare a license, a provenance record and the exact expected
asset paths. Checksums are optional; when present they must be SHA-256 hex
strings (optionally prefixed with ``sha256:``).

This CLI reads JSON only. It does not download anything, generate assets,
open/check TFLite files, build, run inference or measure performance. License
and provenance values are operator claims: shape is checked, truth is not.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

try:
    from check_local_models import EXPECTED_ASSETS
except ModuleNotFoundError:  # imported as a module without scripts/python on sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_local_models import EXPECTED_ASSETS

SHA256_RE = re.compile(r"(?i)^(?:sha256:)?[0-9a-f]{64}$")
CHECKSUM_KEYS = ("checksum_sha256", "checksum", "checksums", "sha256")
UNSET_TOKENS = frozenset(
    {"", "unknown", "tbd", "n/a", "na", "none", "null", "not supplied", "not provided"}
)

TEMPLATE: dict[str, Any] = {
    "schema_version": 1,
    "license": "OPERATOR_SUPPLIED_LICENSE_ID",
    "provenance": {
        "source": "OPERATOR_SUPPLIED_DATASET_OR_VENDOR_RECORD",
        "dataset_manifest": "OPERATOR_SUPPLIED_MANIFEST_OR_OMIT",
        "conversion": "OPERATOR_SUPPLIED_CONVERSION_RECORD_OR_OMIT",
    },
    "assets": [
        {"path": path, "checksum_sha256": None} for path in EXPECTED_ASSETS
    ],
}


def _nonempty_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped or stripped.lower() in UNSET_TOKENS:
        return None
    return stripped


def _validate_checksum(value: Any, where: str) -> bool:
    """Return True when a checksum was actually supplied; None/empty means absent."""
    if value is None:
        return False
    if isinstance(value, str) and value.strip().lower() in UNSET_TOKENS:
        return False
    if not isinstance(value, str) or not SHA256_RE.match(value.strip()):
        raise ValueError(f"{where}: checksum must be a 64-character SHA-256 hex string")
    return True


def _checksum_in_mapping(entry: dict[str, Any], where: str) -> bool:
    supplied = False
    for key in CHECKSUM_KEYS:
        if key not in entry:
            continue
        value = entry[key]
        if isinstance(value, dict):
            for path, checksum in value.items():
                if path not in EXPECTED_ASSETS:
                    raise ValueError(f"{where}: unexpected checksum path {path!r}")
                supplied = _validate_checksum(checksum, f"{where}[{path!r}]") or supplied
        else:
            supplied = _validate_checksum(value, f"{where}: '{key}'") or supplied
    return supplied


def validate(path: Path) -> dict[str, Any]:
    """Validate manifest shape; raise ValueError with a clear reason on failure."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"{path}: cannot read manifest: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: manifest must be a JSON object")

    license_id = _nonempty_text(data.get("license"))
    if license_id is None:
        raise ValueError(f"{path}: missing or empty required key 'license'")

    provenance = data.get("provenance")
    if isinstance(provenance, dict):
        if not any(_nonempty_text(value) for value in provenance.values()):
            raise ValueError(f"{path}: 'provenance' needs at least one non-empty field")
    elif isinstance(provenance, list):
        if not any(_nonempty_text(value) for value in provenance):
            raise ValueError(f"{path}: 'provenance' needs at least one non-empty entry")
    elif _nonempty_text(provenance) is None:
        raise ValueError(f"{path}: missing or empty required key 'provenance'")

    raw_assets = data.get("assets", data.get("expected_assets"))
    if not isinstance(raw_assets, (list, dict)):
        raise ValueError(
            f"{path}: 'assets' must be a list of paths or a path-to-checksum object"
        )

    paths: list[str] = []
    checksum_count = 0
    if isinstance(raw_assets, dict):
        for asset_path, checksum in raw_assets.items():
            where = f"{path}: assets[{asset_path!r}]"
            if not isinstance(asset_path, str) or asset_path not in EXPECTED_ASSETS:
                raise ValueError(f"{where}: path must be exactly one of the expected asset paths")
            if _validate_checksum(checksum, where):
                checksum_count += 1
            paths.append(asset_path)
    else:
        for index, entry in enumerate(raw_assets):
            where = f"{path}: assets[{index}]"
            if isinstance(entry, str):
                asset_path = entry
            elif isinstance(entry, dict):
                asset_path = entry.get("path")
                if _checksum_in_mapping(entry, where):
                    checksum_count += 1
            else:
                raise ValueError(f"{where}: must be a path string or an object with 'path'")
            if not isinstance(asset_path, str) or asset_path not in EXPECTED_ASSETS:
                raise ValueError(f"{where}: path must be exactly one of the expected asset paths")

            paths.append(asset_path)

    if len(set(paths)) != len(paths) or set(paths) != set(EXPECTED_ASSETS):
        missing = sorted(set(EXPECTED_ASSETS) - set(paths))
        extra_or_duplicate = sorted(
            name for name in set(paths) if paths.count(name) > 1 or name not in EXPECTED_ASSETS
        )
        raise ValueError(
            f"{path}: assets must list each expected path exactly once; "
            f"missing={missing}, unexpected_or_duplicate={extra_or_duplicate}"
        )

    checksum_count += _checksum_in_mapping(data, f"{path}: top-level")

    return {
        "license": license_id,
        "provenance_present": True,
        "assets": paths,
        "checksum_count": checksum_count,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog=(
            "Template mode prints placeholder metadata only; it never writes a file. "
            "Validation checks shape, not license truth, provenance truth, asset "
            "existence, checksum match, inference or performance."
        ),
    )
    parser.add_argument(
        "manifest",
        nargs="?",
        type=Path,
        help="operator-supplied JSON manifest to validate",
    )
    parser.add_argument(
        "--template",
        action="store_true",
        help="print a JSON manifest template with placeholder metadata and exact asset paths",
    )
    parser.add_argument(
        "--verify-assets",
        action="store_true",
        help="also verify on-disk hashes, signatures and observable TFLite tensor dtypes",
    )
    parser.add_argument("--asset-base", type=Path, help="directory containing models/ for --verify-assets")
    parser.add_argument("--public-key", type=Path, help="PEM public key for ECDSA P-256 signature verification")
    parser.add_argument("--require-signature", action="store_true", help="fail if signature verification is unavailable")
    parser.add_argument("--require-int8", action="store_true", help="fail if INT8 cannot be confirmed from tensor dtypes")
    args = parser.parse_args()

    if args.template:
        print(json.dumps(TEMPLATE, indent=2))
        return 0
    if args.manifest is None:
        parser.error("provide a manifest path or --template")

    try:
        summary = validate(args.manifest)
    except ValueError as exc:
        print(f"INVALID: {exc}")
        return 1

    checksum = (
        f"{summary['checksum_count']} supplied"
        if summary["checksum_count"]
        else "absent (optional)"
    )
    print("OK: manifest metadata shape is valid (offline; no asset was opened).")
    print(
        f"license={summary['license']} provenance=present "
        f"assets={len(summary['assets'])} checksums={checksum}"
    )
    print(
        "License, provenance and checksums are operator claims; no TFLite load, "
        "inference, build, download or benchmark was performed."
    )

    if args.verify_assets:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from freeze_verifier import verify_model_manifest

        verified = verify_model_manifest(
            args.manifest,
            asset_base=args.asset_base,
            public_key_path=args.public_key,
            require_signature=args.require_signature,
            require_int8=args.require_int8,
        )
        dtypes = sorted({asset["quantization"]["status"] for asset in verified["assets"]})
        print(
            f"Asset check: status={'fail' if verified['violations'] else 'pass'} "
            f"hashes={sum(asset['hash_status'] == 'match' for asset in verified['assets'])} "
            f"signatures={verified['signature_status']} quantization={dtypes}"
        )
        if verified["violations"]:
            print("violation codes: " + ", ".join(sorted({v["code"] for v in verified["violations"]})))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
