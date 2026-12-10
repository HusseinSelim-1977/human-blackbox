"""Validate dataset provenance and license metadata without downloading anything.

The CLI prints only a safe summary: the accepted license identifier and the
presence of provenance/splits. Sample identifiers, paths and URLs are never
printed so that a manifest cannot leak operator-local details through logs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:
    from licensing import ALLOWED_LICENSES, canonical, check_claims
except ModuleNotFoundError:  # imported as a module without scripts/python on sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from licensing import ALLOWED_LICENSES, canonical, check_claims

PROVENANCE_CLASSES = ("REAL", "ACTED", "SYNTHETIC")
REQUIRED_SPLITS = ("train", "val", "test")


def validate(path: Path) -> dict[str, Any]:
    """Return a validated manifest, or raise ValueError with a clear reason."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"{path}: cannot read manifest: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: manifest must be a JSON object")

    license_id = data.get("license")
    if not isinstance(license_id, str) or not license_id.strip():
        raise ValueError(f"{path}: missing or empty required key 'license'")
    try:
        license_entry = canonical(license_id)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None

    for problem in check_claims(license_entry.id, data):
        raise ValueError(f"{path}: {problem}")

    dataset_id = data.get("dataset_id")
    if dataset_id is not None:
        if not isinstance(dataset_id, str) or not dataset_id.strip():
            raise ValueError(f"{path}: 'dataset_id' must be a non-empty string when present")
        try:
            from dataset_catalog import get as get_dataset

            get_dataset(dataset_id.strip())
        except ModuleNotFoundError:
            pass  # catalogue absent in a trimmed checkout; shape still checked
        except KeyError as exc:
            raise ValueError(f"{path}: {exc.args[0]}") from None

    provenance_class = data.get("provenance_class")
    if provenance_class is not None:
        if not isinstance(provenance_class, str) or provenance_class.strip().upper() not in PROVENANCE_CLASSES:
            raise ValueError(
                f"{path}: 'provenance_class' must be one of {', '.join(PROVENANCE_CLASSES)}"
            )

    provenance = data.get("provenance")
    if isinstance(provenance, str):
        if not provenance.strip():
            raise ValueError(f"{path}: required key 'provenance' is empty")
    elif isinstance(provenance, dict):
        if not any(isinstance(value, str) and value.strip() for value in provenance.values()):
            raise ValueError(f"{path}: 'provenance' needs at least one non-empty field")
    else:
        raise ValueError(f"{path}: missing or invalid required key 'provenance'")

    splits = data.get("splits")
    if not isinstance(splits, dict):
        raise ValueError(f"{path}: missing or invalid required key 'splits'")
    for name in REQUIRED_SPLITS:
        if name not in splits:
            raise ValueError(f"{path}: missing split '{name}'")
    return data


def _split_size(value: Any) -> str:
    """Describe a split without printing identifiers or paths."""
    if isinstance(value, (list, tuple)):
        return str(len(value))
    if isinstance(value, dict):
        for key in ("samples", "count", "n"):
            count = value.get(key)
            if isinstance(count, int) and count >= 0:
                return str(count)
    return "not declared"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifest", type=Path, help="operator-supplied JSON manifest")
    parser.add_argument(
        "--verify-freeze",
        action="store_true",
        help="also verify split hashes, subject disjointness and the frozen class map",
    )
    parser.add_argument("--label-map", type=Path, help="frozen label map for --verify-freeze")
    parser.add_argument("--split-root", type=Path, help="base directory for split file paths")
    args = parser.parse_args()

    try:
        data = validate(args.manifest)
    except ValueError as exc:
        raise SystemExit(f"INVALID: {exc}") from exc

    license_entry = canonical(data["license"])
    sizes = ", ".join(
        f"{name}={_split_size(data['splits'][name])}" for name in REQUIRED_SPLITS
    )
    print(
        f"OK: license={license_entry.id} provenance=present splits={sizes} "
        f"commercial_use={'allowed' if license_entry.commercial_use else 'prohibited'} "
        f"redistribution={license_entry.redistribution} "
        f"agreement={'required' if license_entry.requires_agreement else 'not required'}"
    )
    print("Safe summary only: no paths, identifiers or URLs are printed.")

    if args.verify_freeze:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from freeze_verifier import validate_dataset_freeze

        frozen = validate_dataset_freeze(args.manifest, args.label_map, args.split_root)
        reconciliation = frozen.get("reconciliation", {})
        print(
            "Freeze check: "
            f"status={'fail' if frozen['violations'] else 'pass'} "
            f"primary={reconciliation.get('primary_counts')} "
            f"abstention_rate={reconciliation.get('abstention_rate')}"
        )
        if frozen["violations"]:
            print("violation codes: " + ", ".join(sorted({v["code"] for v in frozen["violations"]})))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
