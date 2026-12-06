"""Offline presence check for optional bundled TFLite model assets.

Expects ``models/<name>.tflite`` under the repository root by default; use
``--asset-base`` when the Android assets directory is the intended base (for
example ``app/src/main/assets``). Only file existence is inspected: there is no
download, checksum, interpreter, inference, build or device measurement here.

A MISSING asset selects the deterministic heuristic fallback in ``:localruntime``.
That fallback is an expected runtime mode, not a failed benchmark and not a
model-accuracy or reliability claim. Use ``--require-all`` only when an operator
deliberately wants a nonzero exit for an asset gate.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

EXPECTED_ASSETS: tuple[str, ...] = (
    "models/audio.tflite",
    "models/motion.tflite",
    "models/vision_detector.tflite",
    "models/vision_pose.tflite",
    "models/vision_temporal.tflite",
    "models/fusion.tflite",
)

FALLBACK_NOTE = (
    "MISSING assets select heuristic fallback in :localruntime; that is an "
    "expected mode, not a failed benchmark, model-accuracy result or "
    "reliability claim."
)


def _repo_root(script: Path) -> Path:
    """scripts/python/check_local_models.py -> repository root."""
    return script.resolve().parents[2]


def _asset_base(root: Path, supplied: Path | None) -> Path:
    if supplied is None:
        return root
    return supplied if supplied.is_absolute() else (root / supplied).resolve()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check expected local TFLite asset presence (offline; no downloads).",
        epilog=(
            "PRESENT means the file exists only; no checksum, tensor contract or "
            "inference is verified. " + FALLBACK_NOTE
        ),
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="repository root (default: derived from this script's location)",
    )
    parser.add_argument(
        "--asset-base",
        type=Path,
        default=None,
        help=(
            "directory containing models/ (default: repository root; relative "
            "paths resolve against --root, e.g. app/src/main/assets)"
        ),
    )
    parser.add_argument(
        "--require-all",
        action="store_true",
        help="exit 1 if any expected asset is missing (asset gate only)",
    )
    parser.add_argument("--manifest", type=Path, help="model manifest to verify against assets")
    parser.add_argument("--public-key", type=Path, help="PEM public key for ECDSA P-256 verification")
    parser.add_argument("--require-signature", action="store_true", help="fail if signature verification is unavailable")
    parser.add_argument("--require-int8", action="store_true", help="fail if INT8 cannot be confirmed from tensor dtypes")
    args = parser.parse_args()

    root = args.root.resolve() if args.root else _repo_root(Path(__file__))
    base = _asset_base(root, args.asset_base)

    print("Local model asset check (offline; no downloads, inference or device measurement)")
    print(f"Asset base: {base}")
    missing: list[str] = []
    for relative in EXPECTED_ASSETS:
        present = (base / relative).is_file()
        print(f"  {'PRESENT' if present else 'MISSING'} {relative}")
        if not present:
            missing.append(relative)

    print(f"{len(EXPECTED_ASSETS) - len(missing)}/{len(EXPECTED_ASSETS)} expected assets present.")
    print("PRESENT does not imply a valid model, loaded interpreter or measured result.")
    print(FALLBACK_NOTE)
    print("Rerun this check after placing assets under the asset base; nothing was downloaded.")
    if args.require_all and missing:
        print(
            f"FAIL: --require-all: {len(missing)} expected asset(s) missing "
            f"(locate them under {base} before using this gate)."
        )
        return 1
    if args.require_all:
        print("PASS: --require-all: all expected assets are present (existence only).")
    else:
        print("Informational only: no --require-all, so missing assets do not change the exit code.")

    if args.manifest is not None:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from freeze_verifier import verify_model_manifest

        verified = verify_model_manifest(
            args.manifest,
            asset_base=base,
            public_key_path=args.public_key,
            require_signature=args.require_signature,
            require_int8=args.require_int8,
        )
        print(
            f"Manifest verification: status={'fail' if verified['violations'] else 'pass'} "
            f"signature={verified['signature_status']}"
        )
        if verified["violations"]:
            print("violation codes: " + ", ".join(sorted({v["code"] for v in verified["violations"]})))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
