"""Static catalogue of the datasets named in the training plan (no downloads).

Every entry is a **plan-level record**, not a verified licence. The plan it comes
from states that sizes and licences are approximate and unchecked, so each row
carries ``license_verified: False`` and ``source`` pointing at the plan. Nothing
in this module downloads data, checks a URL, or asserts that a dataset exists in
the form described.

Use :func:`validate_catalog` for a hermetic consistency check, and
:mod:`dataset_manifest` to validate an operator's per-dataset manifest against
this catalogue and the licence registry.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Iterable

try:
    from licensing import canonical
except ModuleNotFoundError:  # imported as a module without scripts/python on sys.path
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
    from licensing import canonical

SOURCE = "docs/DATASETS_AND_TRAINING_PLAN.md"
ACCESS = frozenset({"open", "request", "links"})
MODALITIES = ("audio", "motion", "vision", "context", "mocap")


def _d(
    dataset_id: str,
    name: str,
    modality: str,
    access: str,
    license_id: str,
    use: str,
) -> dict[str, Any]:
    return {
        "id": dataset_id,
        "name": name,
        "modality": modality,
        "access": access,
        "license": license_id,
        "use": use,
        "license_verified": False,
        "source": SOURCE,
    }


DATASETS: tuple[dict[str, Any], ...] = (
    # --- Audio -------------------------------------------------------------
    _d("audioset", "AudioSet", "audio", "links", "link-based", "Distress/impact pretraining pool"),
    _d("fsd50k", "FSD50K", "audio", "open", "cc-by-nc-4.0", "Clean downloadable AudioSet-ontology pool"),
    _d("vggsound", "VGGSound", "audio", "links", "link-based", "Audio-visual pairs"),
    _d("esc-50", "ESC-50", "audio", "open", "cc-by-nc-4.0", "Benchmarks and negatives"),
    _d("urbansound8k", "UrbanSound8K", "audio", "open", "cc-by-nc-4.0", "Urban positives and negatives"),
    _d("mivia-audio-events", "MIVIA Audio Events", "audio", "request", "request-only", "Scream/glass/gunshot in noise"),
    _d("common-voice", "Mozilla Common Voice", "audio", "open", "cc0-1.0", "Speech negatives and Arabic coverage"),
    _d("librispeech", "LibriSpeech", "audio", "open", "cc-by-4.0", "Speech negatives"),
    _d("musan", "MUSAN", "audio", "open", "cc-by-4.0", "Music/speech/noise augmentation"),
    _d("rirs-noises", "RIRS_NOISES", "audio", "open", "cc-by-4.0", "Room impulse responses"),
    _d("demand", "DEMAND", "audio", "open", "cc-by-nc-sa-4.0", "Real-environment noise"),
    _d("wham-noise", "WHAM! noise", "audio", "open", "cc-by-4.0", "Noise augmentation"),
    _d("ravdess", "RAVDESS", "audio", "open", "cc-by-nc-4.0", "Acted vocal distress proxy"),
    _d("crema-d", "CREMA-D", "audio", "open", "cc-by-nc-4.0", "Acted vocal distress proxy"),
    # --- Motion / IMU ------------------------------------------------------
    _d("sisfall", "SisFall", "motion", "open", "research-only", "Core fall training"),
    _d("kfall", "KFall", "motion", "open", "research-only", "Cross-dataset fall testing"),
    _d("fallalld", "FallAllD", "motion", "open", "research-only", "Multi-placement falls + barometer"),
    _d("unimib-shar", "UniMiB SHAR", "motion", "open", "research-only", "Pocket-phone falls and ADL"),
    _d("mobiact", "MobiAct / MobiFall", "motion", "request", "request-only", "Pocket-phone falls and ADL"),
    _d("up-fall", "UP-Fall", "motion", "open", "research-only", "Synchronised IMU + video"),
    _d("umafall", "UMAFall", "motion", "open", "research-only", "Body-placement variety"),
    _d("farseeing", "FARSEEING", "motion", "request", "request-only", "Real-world older-adult falls"),
    _d("capture-24", "Capture-24", "motion", "open", "research-only", "Free-living negatives and pretraining"),
    _d("extrasensory", "ExtraSensory", "motion", "open", "research-only", "Phone/watch context and motion"),
    _d("uah-driveset", "UAH-DriveSet", "motion", "open", "research-only", "Unsafe-driving signals"),
    _d("wisdm", "WISDM", "motion", "open", "research-only", "Everyday activity negatives"),
    _d("uci-har", "UCI-HAR", "motion", "open", "cc-by-4.0", "Everyday activity negatives"),
    _d("pamap2", "PAMAP2", "motion", "open", "research-only", "Everyday activity negatives"),
    _d("hhar", "HHAR", "motion", "open", "research-only", "Everyday activity negatives"),
    # --- Vision ------------------------------------------------------------
    _d("coco-keypoints", "COCO Keypoints", "vision", "open", "cc-by-4.0", "Pose backbone"),
    _d("ntu-rgbd-120", "NTU RGB+D 120", "vision", "request", "request-only", "Skeleton temporal head"),
    _d("ur-fall", "UR Fall Detection", "vision", "open", "research-only", "Small fall test set"),
    _d("le2i", "Le2i Fall", "vision", "open", "research-only", "Fall test set"),
    _d("multicam-fall", "Multicam Fall", "vision", "open", "research-only", "Fall test set"),
    _d("ucf-crime", "UCF-Crime", "vision", "open", "research-only", "Violence/accident cues"),
    _d("xd-violence", "XD-Violence", "vision", "open", "research-only", "Real audio+video fusion"),
    _d("rwf-2000", "RWF-2000", "vision", "request", "request-only", "Fight clips"),
    _d("hockey-fight", "Hockey Fight", "vision", "open", "research-only", "Fight clips"),
    _d("d-fire", "D-Fire", "vision", "open", "research-only", "Fire/smoke head"),
    _d("fasdd", "FASDD", "vision", "open", "research-only", "Fire/smoke head"),
    _d("places365", "Places365", "vision", "open", "research-only", "Scene context"),
    _d("ego4d", "Ego4D", "vision", "request", "request-only", "Large multimodal pretraining"),
    # --- Context / routines ------------------------------------------------
    _d("geolife", "GeoLife", "context", "open", "research-only", "Routine and route deviation"),
    _d("studentlife", "StudentLife", "context", "open", "research-only", "Baseline and anomaly design"),
    _d("gowalla-foursquare", "Gowalla / Foursquare check-ins", "context", "open", "research-only", "Place/time patterns"),
    _d("t-drive", "T-Drive", "context", "open", "research-only", "Vehicle motion patterns"),
    _d("osm-overture", "OpenStreetMap / Overture Maps", "context", "open", "odbl-1.0", "Place directory (attribution)"),
    # --- Motion capture ----------------------------------------------------
    _d("amass", "AMASS", "mocap", "request", "request-only", "Virtual-IMU generation"),
    _d("cmu-mocap", "CMU Mocap", "mocap", "open", "research-only", "Virtual-IMU generation"),
)

BY_ID: dict[str, dict[str, Any]] = {entry["id"]: entry for entry in DATASETS}


def get(dataset_id: str) -> dict[str, Any]:
    """Return a catalogue entry by id; raise ``KeyError`` when unknown."""
    try:
        return BY_ID[dataset_id]
    except KeyError:
        raise KeyError(
            f"unknown dataset id '{dataset_id}'; known ids: " + ", ".join(sorted(BY_ID))
        ) from None


def by_modality(modality: str) -> list[dict[str, Any]]:
    """Return entries for one modality, preserving catalogue order."""
    return [entry for entry in DATASETS if entry["modality"] == modality]


def validate_catalog(entries: Iterable[dict[str, Any]] = DATASETS) -> list[str]:
    """Return consistency problems; an empty list means the catalogue is sound."""
    problems: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        dataset_id = entry.get("id")
        if not isinstance(dataset_id, str) or not dataset_id:
            problems.append(f"entry without a non-empty id: {entry!r}")
            continue
        if dataset_id in seen:
            problems.append(f"duplicate dataset id '{dataset_id}'")
        seen.add(dataset_id)
        if entry.get("modality") not in MODALITIES:
            problems.append(f"{dataset_id}: unknown modality {entry.get('modality')!r}")
        if entry.get("access") not in ACCESS:
            problems.append(f"{dataset_id}: unknown access {entry.get('access')!r}")
        if entry.get("license_verified") is not False:
            problems.append(f"{dataset_id}: plan entries must stay license_verified=False")
        try:
            license_entry = canonical(str(entry.get("license", "")))
        except ValueError as exc:
            problems.append(f"{dataset_id}: {exc}")
            continue
        if entry.get("access") == "request" and not license_entry.requires_agreement:
            problems.append(f"{dataset_id}: request access needs an agreement licence")
        if entry.get("access") in ("request", "links") and (
            license_entry.redistribution == "allowed"
        ):
            problems.append(f"{dataset_id}: {entry['access']} access cannot allow redistribution")
    return problems


def summary(entries: Iterable[dict[str, Any]] = DATASETS) -> dict[str, Any]:
    """Count entries by modality and access without claiming any data exists."""
    entries = list(entries)
    modalities = {name: 0 for name in MODALITIES}
    access = {name: 0 for name in sorted(ACCESS)}
    for entry in entries:
        if entry.get("modality") in modalities:
            modalities[entry["modality"]] += 1
        if entry.get("access") in access:
            access[entry["access"]] += 1
    return {
        "total": len(entries),
        "by_modality": modalities,
        "by_access": access,
        "license_verified": sum(1 for e in entries if e.get("license_verified") is True),
        "source": SOURCE,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="store_true", help="print counts by modality/access")
    parser.add_argument("--modality", choices=MODALITIES, help="list one modality")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    parser.add_argument("--check", action="store_true", help="validate catalogue consistency")
    args = parser.parse_args(argv)

    if args.check:
        problems = validate_catalog()
        if problems:
            for problem in problems:
                print(f"INVALID: {problem}", file=sys.stderr)
            return 1
        print(f"OK: catalogue consistent ({len(DATASETS)} plan entries, licenses unverified)")
        return 0

    entries = by_modality(args.modality) if args.modality else list(DATASETS)
    if args.json:
        print(json.dumps(entries, indent=2, sort_keys=True))
        return 0
    if args.modality:
        for entry in entries:
            print(f"{entry['id']}\t{entry['access']}\t{entry['license']}\t{entry['name']}")
        return 0
    info = summary()
    print(
        f"Catalogue: {info['total']} plan entries from {info['source']}; "
        f"license_verified={info['license_verified']}"
    )
    print("by modality: " + ", ".join(f"{k}={v}" for k, v in info["by_modality"].items()))
    print("by access: " + ", ".join(f"{k}={v}" for k, v in info["by_access"].items()))
    print("Nothing here was downloaded or licence-checked; see the source plan.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
