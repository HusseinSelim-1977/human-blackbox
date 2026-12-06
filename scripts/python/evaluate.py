"""Evaluate operator-supplied predictions from offline CSV files.

The runner consumes prediction files only. It does not execute models, infer
missing data, or claim measured results for fields absent from its inputs.
Undefined cells are emitted as ``[INSERT MEASURED VALUE]``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

if __package__:
    from .statistics import (
        UNMEASURED,
        bootstrap_macro_f1_ci,
        bootstrap_rate_ci,
        classification_metrics,
        confusion_matrix,
        detect_scipy_capability,
        holm_bonferroni,
        mcnemar_test,
        merge_refractory_episodes,
        wilson_rate_per_hour_interval,
    )
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.python.statistics import (
        UNMEASURED,
        bootstrap_macro_f1_ci,
        bootstrap_rate_ci,
        classification_metrics,
        confusion_matrix,
        detect_scipy_capability,
        holm_bonferroni,
        mcnemar_test,
        merge_refractory_episodes,
        wilson_rate_per_hour_interval,
    )

TOOL_VERSION = "0.1.0"

PRIMARY_CLASSES: tuple[str, ...] = (
    "Fall",
    "Vehicular Crash",
    "Physical Assault",
    "Normal Daily Activity",
)
NORMAL_CLASS = "Normal Daily Activity"
CONFIGURATIONS: tuple[str, ...] = (
    "audio_only",
    "motion_only",
    "vision_only",
    "bimodal_audio_motion",
    "full_trimodal_context_aware",
)
FULL_CONFIG = CONFIGURATIONS[-1]
ABLATIONS: tuple[str, ...] = CONFIGURATIONS[:-1]
SEEDS: tuple[int, ...] = (0, 1, 2, 3, 4)

REQUIRED_COLUMNS: tuple[str, ...] = (
    "seed",
    "config",
    "window_id",
    "subject_id",
    "true_label",
    "predicted_label",
    "score_by_class",
    "timestamp",
    "event_flag",
)
ONSETS_COLUMNS: tuple[str, ...] = ("subject_id", "onset_timestamp")
DERIVED_COLUMNS: tuple[str, ...] = (
    "source_file",
    "canonical_true_label",
    "canonical_predicted_label",
    "abstained",
    "alerting",
    "correct",
    "negative_stream_window",
)

REFRACTORY_SECONDS = 60.0
DETECTION_TOLERANCE_SECONDS = 2.0
BOOTSTRAP_RESAMPLES = 1000
BOOTSTRAP_SEED = 20251201
DETECTION_BOOTSTRAP_SEED = 20251202
ALPHA = 0.05

ABSTENTION_TOKENS = frozenset(
    {"", "abstain", "abstained", "abstention", "unknown", "none", "n/a", "na", "null"}
)
TRUE_FLAG_TOKENS = frozenset({"1", "true", "yes", "y", "event", "positive"})
FALSE_FLAG_TOKENS = frozenset({"0", "false", "no", "n", "negative"})

# Quantities outside the supplied prediction/onset inputs. Values are never
# estimated from predictions, even when predictions are complete.
UNMEASURED_PROTOCOL_FIELDS: dict[str, str] = {
    "detection_to_alert_latency_seconds": UNMEASURED,
    "end_to_end_latency_seconds": UNMEASURED,
    "peak_rss_bytes": UNMEASURED,
    "sustained_cpu_cores": UNMEASURED,
    "battery_drain_per_hour": UNMEASURED,
    "device_temperature_celsius": UNMEASURED,
    "device_model": UNMEASURED,
    "os_version": UNMEASURED,
    "dataset_manifest_sha256": UNMEASURED,
    "model_sha256": UNMEASURED,
    "negative_stream_composition": UNMEASURED,
}


@dataclass(frozen=True)
class PredictionRow:
    """Holds one validated prediction window from an operator-supplied CSV."""

    seed: int
    config: str
    window_id: str
    subject_id: str
    true_label: str
    predicted_label: str
    score_by_class: str
    timestamp: float
    event_flag: bool
    source_file: str
    extras: dict[str, str] = field(default_factory=dict)

    @property
    def abstained(self) -> bool:
        """Reports whether the row contains no scorable predicted class."""
        return self.predicted_label == ""

    @property
    def alerting(self) -> bool:
        """Reports whether a non-abstaining row decisions an event."""
        return not self.abstained and self.predicted_label != NORMAL_CLASS

    @property
    def correct(self) -> bool:
        """Reports correctness; abstention never counts as correct."""
        return not self.abstained and self.predicted_label == self.true_label


@dataclass(frozen=True)
class OnsetRow:
    """Holds one operator-supplied event onset annotation."""

    subject_id: str
    onset_timestamp: float
    window_id: str = ""
    event_label: str | None = None
    seed: int | None = None
    config: str | None = None

    def applies_to(self, seed: int, config: str) -> bool:
        """Reports whether this annotation belongs to the requested cell."""
        if self.seed is not None and self.seed != seed:
            return False
        if self.config is not None and self.config not in {"all", config}:
            return False
        return True


def _label_index() -> dict[str, str]:
    """Maps case-insensitive class spellings to the frozen class names."""
    return {label.casefold(): label for label in PRIMARY_CLASSES}


def canonical_label(value: str, *, allow_abstention: bool) -> str:
    """Canonicalises a label, returning an empty string for abstention."""
    text = value.strip()
    if text.casefold() in ABSTENTION_TOKENS:
        if allow_abstention:
            return ""
        raise ValueError(f"true_label must name a primary class, got {value!r}")
    index = _label_index()
    canonical = index.get(text.casefold())
    if canonical is None:
        raise ValueError(f"label {value!r} is not one of the frozen primary classes")
    return canonical


def _parse_flag(value: str, location: str) -> bool:
    """Parses an explicit event flag and rejects ambiguous spellings."""
    text = value.strip().lower()
    if text in TRUE_FLAG_TOKENS:
        return True
    if text in FALSE_FLAG_TOKENS:
        return False
    raise ValueError(f"{location}: event_flag must be a boolean-like value, got {value!r}")


def _parse_seed(value: str, location: str) -> int:
    """Parses a seed and restricts it to the five frozen fixture seeds."""
    try:
        seed = int(value.strip())
    except ValueError as exc:
        raise ValueError(f"{location}: seed must be an integer, got {value!r}") from exc
    if seed not in SEEDS:
        raise ValueError(f"{location}: seed must be one of {list(SEEDS)}, got {seed}")
    return seed


def _parse_float(value: str, location: str, name: str) -> float:
    """Parses a finite floating-point field."""
    try:
        number = float(value.strip())
    except ValueError as exc:
        raise ValueError(f"{location}: {name} must be numeric, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{location}: {name} must be finite, got {value!r}")
    return number


def _open_csv(path: Path, required: Sequence[str]) -> tuple[Any, Any, dict[str, str]]:
    """Opens a CSV and validates that all required columns are present."""
    if not path.is_file():
        raise ValueError(f"{path}: prediction/onset file does not exist")
    handle = path.open("r", encoding="utf-8-sig", newline="")
    reader = csv.DictReader(handle)
    original_header = reader.fieldnames or []
    header = [name.strip() for name in original_header]
    if len(set(header)) != len(header):
        handle.close()
        raise ValueError(f"{path}: duplicate column names after whitespace trimming")
    missing = [name for name in required if name not in header]
    if missing:
        handle.close()
        raise ValueError(f"{path}: missing required columns: {', '.join(missing)}")
    return handle, reader, dict(zip(header, original_header))


def _row_values(raw: dict[str, Any], column_map: dict[str, str]) -> dict[str, str]:
    """Returns stripped CSV values keyed by normalised column names."""
    values: dict[str, str] = {}
    for normalized, original in column_map.items():
        value = raw.get(original)
        values[normalized] = "" if value is None else str(value).strip()
    return values


def load_predictions(paths: Sequence[Path | str]) -> list[PredictionRow]:
    """Loads and validates all operator-supplied prediction CSV files."""
    if not paths:
        raise ValueError("at least one prediction CSV must be supplied")
    rows: list[PredictionRow] = []
    seen: set[tuple[int, str, str, str]] = set()
    for raw_path in paths:
        path = Path(raw_path)
        handle, reader, column_map = _open_csv(path, REQUIRED_COLUMNS)
        with handle:
            for line_number, raw in enumerate(reader, start=2):
                location = f"{path}:{line_number}"
                if None in raw:
                    raise ValueError(f"{location}: more values than declared columns")
                values = _row_values(raw, column_map)
                seed = _parse_seed(values["seed"], location)
                config = values["config"]
                if config not in CONFIGURATIONS:
                    raise ValueError(f"{location}: unknown config {config!r}")
                window_id = values["window_id"]
                subject_id = values["subject_id"]
                if not window_id or not subject_id:
                    raise ValueError(f"{location}: window_id and subject_id must be non-empty")
                key = (seed, config, subject_id, window_id)
                if key in seen:
                    raise ValueError(f"{location}: duplicate prediction key {key}")
                seen.add(key)
                true_label = canonical_label(values["true_label"], allow_abstention=False)
                predicted_label = canonical_label(
                    values["predicted_label"], allow_abstention=True
                )
                timestamp = _parse_float(values["timestamp"], location, "timestamp")
                event_flag = _parse_flag(values["event_flag"], location)
                extras = {
                    name: value
                    for name, value in values.items()
                    if name not in REQUIRED_COLUMNS
                }
                rows.append(
                    PredictionRow(
                        seed=seed,
                        config=config,
                        window_id=window_id,
                        subject_id=subject_id,
                        true_label=true_label,
                        predicted_label=predicted_label,
                        score_by_class=values["score_by_class"],
                        timestamp=timestamp,
                        event_flag=event_flag,
                        source_file=str(path),
                        extras=extras,
                    )
                )
    if not rows:
        raise ValueError("prediction CSV files contain no rows")
    return rows


def load_onsets(path: Path | str | None) -> list[OnsetRow] | None:
    """Loads optional event onsets; absence remains explicitly unmeasured."""
    if path is None:
        return None
    onsets: list[OnsetRow] = []
    handle, reader, column_map = _open_csv(Path(path), ONSETS_COLUMNS)
    with handle:
        for line_number, raw in enumerate(reader, start=2):
            location = f"{path}:{line_number}"
            values = _row_values(raw, column_map)
            subject_id = values["subject_id"]
            if not subject_id:
                raise ValueError(f"{location}: subject_id must be non-empty")
            timestamp = _parse_float(values["onset_timestamp"], location, "onset_timestamp")
            event_label: str | None = None
            if values.get("event_label"):
                event_label = canonical_label(values["event_label"], allow_abstention=False)
            seed: int | None = None
            if values.get("seed"):
                seed = _parse_seed(values["seed"], location)
            config: str | None = None
            if values.get("config"):
                config = values["config"]
                if config not in {*CONFIGURATIONS, "all"}:
                    raise ValueError(f"{location}: unknown config {config!r}")
            onsets.append(
                OnsetRow(
                    subject_id=subject_id,
                    onset_timestamp=timestamp,
                    window_id=values.get("window_id", ""),
                    event_label=event_label,
                    seed=seed,
                    config=config,
                )
            )
    return onsets


def _sha256(path: Path) -> str:
    """Computes the SHA-256 digest of a file in bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_positive_hours(hours: float | None) -> float | None:
    """Validates an explicitly supplied positive negative-stream duration."""
    if hours is None:
        return None
    if isinstance(hours, bool) or not math.isfinite(float(hours)) or hours <= 0.0:
        raise ValueError("negative-stream hours must be finite and positive")
    return float(hours)


def _write_json(path: Path, payload: Any) -> None:
    """Writes deterministic JSON with a trailing newline."""
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _confusion_payload(rows: Sequence[PredictionRow]) -> dict[str, Any]:
    """Produces the confusion-matrix payload for one configuration/seed cell."""
    pairs = [(row.true_label, row.predicted_label) for row in rows if not row.abstained]
    if not rows:
        matrix: dict[str, Any] = {
            "classes": list(PRIMARY_CLASSES),
            "counts": [[UNMEASURED for _ in PRIMARY_CLASSES] for _ in PRIMARY_CLASSES],
            "row_normalized_percent": [
                [UNMEASURED for _ in PRIMARY_CLASSES] for _ in PRIMARY_CLASSES
            ],
            "support": {label: UNMEASURED for label in PRIMARY_CLASSES},
        }
    else:
        matrix = confusion_matrix(pairs, PRIMARY_CLASSES)
    matrix["status"] = "measured" if rows else "missing_input"
    matrix["rows_total"] = len(rows)
    matrix["scored_rows"] = len(pairs)
    matrix["abstained_rows"] = sum(row.abstained for row in rows)
    return matrix


def _metric_cell(
    rows: Sequence[PredictionRow],
    *,
    bootstrap_resamples: int,
    bootstrap_seed: int,
) -> dict[str, Any]:
    """Computes metrics for one configuration/seed cell."""
    pairs = [(row.true_label, row.predicted_label) for row in rows if not row.abstained]
    if not rows:
        return {
            "status": "missing_input",
            "rows_total": 0,
            "scored_rows": 0,
            "abstained_rows": 0,
            "per_class": {
                label: {
                    "precision": UNMEASURED,
                    "recall": UNMEASURED,
                    "f1": UNMEASURED,
                    "support": UNMEASURED,
                    "predicted_support": UNMEASURED,
                    "true_positive": UNMEASURED,
                }
                for label in PRIMARY_CLASSES
            },
            "support": {label: UNMEASURED for label in PRIMARY_CLASSES},
            "prediction_support": {label: UNMEASURED for label in PRIMARY_CLASSES},
            "macro_precision": UNMEASURED,
            "macro_recall": UNMEASURED,
            "macro_f1": UNMEASURED,
            "macro_components": {"precision": 0, "recall": 0, "f1": 0},
            "pooled_accuracy": UNMEASURED,
            "correct": UNMEASURED,
            "bootstrap_macro_f1_95_ci": {
                "lower": UNMEASURED,
                "upper": UNMEASURED,
                "resamples": bootstrap_resamples,
                "valid_resamples": 0,
                "seed": bootstrap_seed,
                "method": "percentile bootstrap",
                "note": "no operator-supplied rows",
            },
        }
    metrics = classification_metrics(pairs, PRIMARY_CLASSES)
    metrics["status"] = "measured"
    metrics["rows_total"] = len(rows)
    metrics["abstained_rows"] = sum(row.abstained for row in rows)
    metrics["bootstrap_macro_f1_95_ci"] = bootstrap_macro_f1_ci(
        pairs,
        PRIMARY_CLASSES,
        resamples=bootstrap_resamples,
        seed=bootstrap_seed,
    )
    return metrics


def _fpr_cell(
    rows: Sequence[PredictionRow],
    *,
    hours: float | None,
    refractory_seconds: float,
) -> dict[str, Any]:
    """Computes false alarms per hour for one negative-stream cell."""
    negative_rows = [row for row in rows if not row.event_flag]
    alert_windows = [row for row in negative_rows if row.alerting]
    episodes = merge_refractory_episodes(
        [row.timestamp for row in alert_windows], refractory_seconds
    )
    payload: dict[str, Any] = {
        "negative_rows": len(negative_rows),
        "alerting_windows": len(alert_windows),
        "episodes": len(episodes),
        "episode_timestamps": [episode[0] for episode in episodes],
        "refractory_seconds": refractory_seconds,
        "hours": hours if hours is not None else UNMEASURED,
        "false_alarms_per_hour": UNMEASURED,
        "wilson_95_ci": UNMEASURED,
        "status": "unmeasured",
    }
    if hours is None:
        payload["reason"] = "operator did not supply negative-stream hours"
        return payload
    if not negative_rows:
        payload["reason"] = "no operator-supplied negative-stream windows"
        return payload
    bins = max(1, math.ceil(hours * 3600.0 / refractory_seconds))
    interval = wilson_rate_per_hour_interval(len(episodes), hours, refractory_seconds)
    payload.update(
        {
            "false_alarms_per_hour": len(episodes) / hours,
            "wilson_95_ci": (
                UNMEASURED
                if interval == UNMEASURED
                else {"lower": interval[0], "upper": interval[1]}
            ),
            "wilson_bins": bins,
            "wilson_method": (
                "Wilson score interval over refractory-length bins, scaled to one hour"
            ),
            "status": "measured",
        }
    )
    if interval == UNMEASURED:
        payload["reason"] = "episode count exceeds bins implied by supplied hours"
        payload["status"] = "inconsistent_input"
    return payload


def _correctness_map(
    rows: Sequence[PredictionRow],
) -> dict[tuple[int, str, str], tuple[str, bool]]:
    """Maps seeds, subjects and windows to paired correctness outcomes."""
    return {
        (row.seed, row.subject_id, row.window_id): (row.true_label, row.correct)
        for row in rows
    }


def _mcnemar_stats(
    rows: Sequence[PredictionRow],
    *,
    alpha: float,
    scipy_available: bool,
) -> dict[str, Any]:
    """Computes four paired McNemar tests and their Holm correction."""
    full_rows = [row for row in rows if row.config == FULL_CONFIG]
    full_map = _correctness_map(full_rows)
    comparisons: dict[str, dict[str, Any]] = {}
    raw_pvalues: dict[str, float] = {}
    for ablation in ABLATIONS:
        ablation_map = _correctness_map(
            [row for row in rows if row.config == ablation]
        )
        discordant_b = 0
        discordant_c = 0
        paired_windows = 0
        mismatched_labels = 0
        per_seed: dict[str, dict[str, int]] = {}
        for seed in SEEDS:
            full_seed = {
                (subject, window): outcome
                for (row_seed, subject, window), outcome in full_map.items()
                if row_seed == seed
            }
            ablation_seed = {
                (subject, window): outcome
                for (row_seed, subject, window), outcome in ablation_map.items()
                if row_seed == seed
            }
            keys = sorted(set(full_seed) & set(ablation_seed))
            b_seed = 0
            c_seed = 0
            for key in keys:
                full_label, full_correct = full_seed[key]
                ablation_label, ablation_correct = ablation_seed[key]
                if full_label != ablation_label:
                    mismatched_labels += 1
                    continue
                paired_windows += 1
                b_seed += int(full_correct and not ablation_correct)
                c_seed += int(ablation_correct and not full_correct)
            discordant_b += b_seed
            discordant_c += c_seed
            per_seed[str(seed)] = {"paired_windows": len(keys), "b": b_seed, "c": c_seed}
        result = mcnemar_test(discordant_b, discordant_c, scipy_available=scipy_available)
        result.update(
            {
                "paired_windows": paired_windows,
                "skipped_true_label_mismatch": mismatched_labels,
                "per_seed": per_seed,
                "corrected_p": UNMEASURED,
                "significant": UNMEASURED,
            }
        )
        if paired_windows == 0:
            result["status"] = "unmeasured"
            result["reason"] = "no paired windows for this ablation"
            for key in (
                "statistic",
                "asymptotic_no_continuity_p",
                "exact_binomial_p",
                "primary_p",
            ):
                result[key] = UNMEASURED
        else:
            result["status"] = "measured"
            raw_pvalues[ablation] = float(result["primary_p"])
        comparisons[ablation] = result

    correction = holm_bonferroni(raw_pvalues, alpha=alpha)
    for name, entry in correction["comparisons"].items():
        comparisons[name]["corrected_p"] = entry["corrected_p"]
        comparisons[name]["significant"] = entry["significant"]
    correction["excluded_comparisons"] = {
        name: "no paired windows"
        for name in comparisons
        if name not in raw_pvalues
    }
    return {
        "comparisons": comparisons,
        "holm_bonferroni": correction,
        "scipy_capability_detected": scipy_available,
        "note": (
            "Primary method is chi-square without continuity correction when SciPy "
            "capability is detected; otherwise the exact binomial fallback is used."
        ),
    }


def _detection_stats(
    rows: Sequence[PredictionRow],
    onsets: Sequence[OnsetRow] | None,
    *,
    tolerance_seconds: float,
    refractory_seconds: float,
    bootstrap_resamples: int,
) -> dict[str, Any]:
    """Computes onset matching from operator-supplied fused decisions."""
    metadata = {
        "tolerance_seconds": tolerance_seconds,
        "refractory_seconds": refractory_seconds,
        "definition": (
            "A fused, non-abstaining event decision within +/- tolerance of a supplied "
            "onset; consecutive alerting windows are merged under the refractory."
        ),
    }
    if onsets is None:
        return {
            "status": "unmeasured",
            "reason": "no operator-supplied onset annotations",
            "detected": UNMEASURED,
            "annotations": UNMEASURED,
            "detection_rate": UNMEASURED,
            "bootstrap_95_ci": UNMEASURED,
            **metadata,
        }

    per_seed: dict[str, Any] = {}
    all_flags: list[bool] = []
    all_details: list[dict[str, Any]] = []
    for seed in SEEDS:
        alerts_by_subject: dict[str, list[tuple[float, str]]] = defaultdict(list)
        for row in rows:
            if row.seed == seed and row.config == FULL_CONFIG and row.alerting:
                alerts_by_subject[row.subject_id].append((row.timestamp, row.predicted_label))
        details: list[dict[str, Any]] = []
        for onset in onsets:
            if not onset.applies_to(seed, FULL_CONFIG):
                continue
            candidates = [
                (timestamp, label)
                for timestamp, label in alerts_by_subject.get(onset.subject_id, [])
                if abs(timestamp - onset.onset_timestamp) <= tolerance_seconds
                and (onset.event_label is None or label == onset.event_label)
            ]
            episodes = merge_refractory_episodes(
                [timestamp for timestamp, _ in candidates], refractory_seconds
            )
            details.append(
                {
                    "subject_id": onset.subject_id,
                    "onset_timestamp": onset.onset_timestamp,
                    "event_label": onset.event_label if onset.event_label else UNMEASURED,
                    "matching_windows": len(candidates),
                    "merged_episodes": len(episodes),
                    "detected": bool(episodes),
                }
            )
        flags = [entry["detected"] for entry in details]
        all_flags.extend(flags)
        all_details.extend(details)
        if not flags:
            per_seed[str(seed)] = {
                "status": "unmeasured",
                "reason": "no applicable onset annotations",
                "annotations": 0,
                "detected": UNMEASURED,
                "detection_rate": UNMEASURED,
                "bootstrap_95_ci": UNMEASURED,
                "details": [],
            }
            continue
        detected = sum(flags)
        per_seed[str(seed)] = {
            "status": "measured",
            "annotations": len(flags),
            "detected": detected,
            "detection_rate": detected / len(flags),
            "bootstrap_95_ci": bootstrap_rate_ci(
                flags,
                resamples=bootstrap_resamples,
                seed=DETECTION_BOOTSTRAP_SEED,
            ),
            "details": details,
        }
    if not all_flags:
        return {
            "status": "unmeasured",
            "reason": "no applicable onset annotations",
            "detected": UNMEASURED,
            "annotations": 0,
            "detection_rate": UNMEASURED,
            "bootstrap_95_ci": UNMEASURED,
            **metadata,
        }
    detected = sum(all_flags)
    return {
        "status": "measured",
        "annotations": len(all_flags),
        "detected": detected,
        "detection_rate": detected / len(all_flags),
        "bootstrap_95_ci": bootstrap_rate_ci(
            all_flags,
            resamples=bootstrap_resamples,
            seed=DETECTION_BOOTSTRAP_SEED,
        ),
        "per_seed": per_seed,
        "details": all_details,
        **metadata,
    }


def _write_merged_csv(path: Path, rows: Sequence[PredictionRow]) -> None:
    """Writes all supplied rows with transparent derived flags."""
    extra_columns = sorted(
        {name for row in rows for name in row.extras if name not in DERIVED_COLUMNS}
    )
    fieldnames = [*REQUIRED_COLUMNS, *extra_columns, *DERIVED_COLUMNS]
    ordered = sorted(
        rows,
        key=lambda row: (
            row.config,
            row.seed,
            row.subject_id,
            row.window_id,
            row.timestamp,
        ),
    )
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in ordered:
            record: dict[str, Any] = {
                "seed": row.seed,
                "config": row.config,
                "window_id": row.window_id,
                "subject_id": row.subject_id,
                "true_label": row.true_label,
                "predicted_label": row.predicted_label,
                "score_by_class": row.score_by_class,
                "timestamp": row.timestamp,
                "event_flag": int(row.event_flag),
                **row.extras,
                "source_file": row.source_file,
                "canonical_true_label": row.true_label,
                "canonical_predicted_label": row.predicted_label,
                "abstained": int(row.abstained),
                "alerting": int(row.alerting),
                "correct": int(row.correct),
                "negative_stream_window": int(not row.event_flag),
            }
            writer.writerow(record)


def _validate_parameters(
    *,
    refractory_seconds: float,
    tolerance_seconds: float,
    bootstrap_resamples: int,
    alpha: float,
    fpr_config: str,
) -> None:
    """Rejects invalid evaluation parameters before any output is written."""
    if not math.isfinite(refractory_seconds) or refractory_seconds <= 0.0:
        raise ValueError("refractory_seconds must be finite and positive")
    if not math.isfinite(tolerance_seconds) or tolerance_seconds < 0.0:
        raise ValueError("detection_tolerance_seconds must be finite and non-negative")
    if bootstrap_resamples < 1:
        raise ValueError("bootstrap_resamples must be positive")
    if not math.isfinite(alpha) or not 0.0 < alpha < 1.0:
        raise ValueError("alpha must lie strictly between 0 and 1")
    if fpr_config not in CONFIGURATIONS:
        raise ValueError(f"unknown fpr_config {fpr_config!r}")


def run_evaluation(
    prediction_paths: Sequence[Path | str],
    output_dir: Path | str,
    *,
    negative_hours: float | None = None,
    onsets_path: Path | str | None = None,
    refractory_seconds: float = REFRACTORY_SECONDS,
    detection_tolerance_seconds: float = DETECTION_TOLERANCE_SECONDS,
    bootstrap_resamples: int = BOOTSTRAP_RESAMPLES,
    bootstrap_seed: int = BOOTSTRAP_SEED,
    alpha: float = ALPHA,
    fpr_config: str = FULL_CONFIG,
    command: str | None = None,
) -> dict[str, Path]:
    """Writes the evaluation artifacts and returns their paths.

    All values derive from the supplied CSV files. Cells that cannot be
    computed from those files contain ``UNMEASURED`` rather than an estimate.
    """
    _validate_parameters(
        refractory_seconds=refractory_seconds,
        tolerance_seconds=detection_tolerance_seconds,
        bootstrap_resamples=bootstrap_resamples,
        alpha=alpha,
        fpr_config=fpr_config,
    )
    hours = _validate_positive_hours(negative_hours)
    rows = load_predictions(prediction_paths)
    onsets = load_onsets(onsets_path)
    scipy_available = detect_scipy_capability()

    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    confusion_dir = destination / "confusion_matrices"
    confusion_dir.mkdir(parents=True, exist_ok=True)

    metrics_cells: dict[str, dict[str, Any]] = {}
    confusion_paths: dict[str, Path] = {}
    cell_rows: dict[tuple[str, int], list[PredictionRow]] = {
        (config, seed): [
            row for row in rows if row.config == config and row.seed == seed
        ]
        for config in CONFIGURATIONS
        for seed in SEEDS
    }
    for config in CONFIGURATIONS:
        metrics_cells[config] = {}
        for seed in SEEDS:
            cell = cell_rows[(config, seed)]
            metrics_cells[config][str(seed)] = _metric_cell(
                cell,
                bootstrap_resamples=bootstrap_resamples,
                bootstrap_seed=bootstrap_seed,
            )
            name = f"{config}__seed{seed}.json"
            confusion_paths[f"{config}/{seed}"] = confusion_dir / name
            _write_json(confusion_paths[f"{config}/{seed}"], _confusion_payload(cell))

    fpr_cells = {
        str(seed): _fpr_cell(
            [
                row
                for row in cell_rows[(fpr_config, seed)]
            ],
            hours=hours,
            refractory_seconds=refractory_seconds,
        )
        for seed in SEEDS
    }
    pooled_negative = [
        row for row in rows if row.config == fpr_config and not row.event_flag
    ]
    fpr_pooled = _fpr_cell(
        pooled_negative,
        hours=None if hours is None else hours * len(SEEDS),
        refractory_seconds=refractory_seconds,
    )
    fpr_pooled[
        "note"
    ] = "Pooled denominator uses the operator-supplied hours once per frozen seed."

    stats = {
        "false_alarms_per_hour": {
            "config": fpr_config,
            "hours_per_seed": hours if hours is not None else UNMEASURED,
            "per_seed": fpr_cells,
            "pooled": fpr_pooled,
        },
        "mcnemar_holm": _mcnemar_stats(
            rows, alpha=alpha, scipy_available=scipy_available
        ),
        "detection": _detection_stats(
            rows,
            onsets,
            tolerance_seconds=detection_tolerance_seconds,
            refractory_seconds=refractory_seconds,
            bootstrap_resamples=bootstrap_resamples,
        ),
        "bootstrap": {
            "resamples": bootstrap_resamples,
            "macro_f1_seed": bootstrap_seed,
            "detection_seed": DETECTION_BOOTSTRAP_SEED,
            "interval_percentiles": [2.5, 97.5],
            "macro_f1_95_ci_by_cell": {
                config: {
                    str(seed): metrics_cells[config][str(seed)][
                        "bootstrap_macro_f1_95_ci"
                    ]
                    for seed in SEEDS
                }
                for config in CONFIGURATIONS
            },
        },
        "unmeasured": dict(UNMEASURED_PROTOCOL_FIELDS),
    }

    metrics = {
        "tool_version": TOOL_VERSION,
        "primary_classes": list(PRIMARY_CLASSES),
        "configurations": list(CONFIGURATIONS),
        "seeds": list(SEEDS),
        "abstention_policy": (
            "Abstaining predictions are excluded from precision/recall/F1 and "
            "accuracy denominators and are counted separately."
        ),
        "cells": metrics_cells,
        "unmeasured": dict(UNMEASURED_PROTOCOL_FIELDS),
    }

    merged_path = destination / "predictions_merged.csv"
    metrics_path = destination / "metrics.json"
    stats_path = destination / "stats.json"
    manifest_path = destination / "run_manifest.json"
    _write_merged_csv(merged_path, rows)
    _write_json(metrics_path, metrics)
    _write_json(stats_path, stats)

    inputs: list[dict[str, Any]] = []
    for raw_path in prediction_paths:
        path = Path(raw_path)
        inputs.append(
            {
                "role": "predictions",
                "path": str(path),
                "sha256": _sha256(path),
                "size_bytes": path.stat().st_size,
            }
        )
    if onsets_path is not None:
        path = Path(onsets_path)
        inputs.append(
            {
                "role": "onsets",
                "path": str(path),
                "sha256": _sha256(path),
                "size_bytes": path.stat().st_size,
            }
        )
    manifest = {
        "tool_version": TOOL_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "command": command if command is not None else "library call",
        "python_version": sys.version.split()[0],
        "scipy_capability_detected": scipy_available,
        "parameters": {
            "negative_hours": hours if hours is not None else UNMEASURED,
            "refractory_seconds": refractory_seconds,
            "detection_tolerance_seconds": detection_tolerance_seconds,
            "bootstrap_resamples": bootstrap_resamples,
            "bootstrap_seed": bootstrap_seed,
            "alpha": alpha,
            "fpr_config": fpr_config,
        },
        "inputs": inputs,
        "counts": {
            "prediction_rows": len(rows),
            "onsets": len(onsets) if onsets is not None else UNMEASURED,
            "configuration_seed_cells": len(CONFIGURATIONS) * len(SEEDS),
            "missing_configuration_seed_cells": sum(
                metric["status"] == "missing_input"
                for config in CONFIGURATIONS
                for metric in metrics_cells[config].values()
            ),
        },
        "outputs": {
            "predictions_merged.csv": str(merged_path),
            "metrics.json": str(metrics_path),
            "confusion_matrices": str(confusion_dir),
            "stats.json": str(stats_path),
            "run_manifest.json": str(manifest_path),
        },
    }
    _write_json(manifest_path, manifest)
    return {
        "predictions_merged.csv": merged_path,
        "metrics.json": metrics_path,
        "confusion_matrices": confusion_dir,
        "stats.json": stats_path,
        "run_manifest.json": manifest_path,
    }


def build_parser() -> argparse.ArgumentParser:
    """Builds the authoritative command-line flag list."""
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate operator-supplied prediction CSVs without running models "
            "or inventing unmeasured results."
        )
    )
    parser.add_argument(
        "--predictions",
        nargs="+",
        required=True,
        type=Path,
        metavar="CSV",
        help="operator-supplied prediction CSV file(s)",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="directory for generated evaluation artifacts",
    )
    parser.add_argument(
        "--negative-hours",
        type=float,
        default=None,
        help="explicit duration of the continuous negative streams (positive)",
    )
    parser.add_argument(
        "--onsets",
        type=Path,
        default=None,
        help="optional CSV with subject_id and onset_timestamp columns",
    )
    parser.add_argument(
        "--refractory-seconds",
        type=float,
        default=REFRACTORY_SECONDS,
        help="refractory used to merge alerting windows (default: 60)",
    )
    parser.add_argument(
        "--detection-tolerance-seconds",
        type=float,
        default=DETECTION_TOLERANCE_SECONDS,
        help="onset matching tolerance in seconds (default: 2.0)",
    )
    parser.add_argument(
        "--bootstrap-resamples",
        type=int,
        default=BOOTSTRAP_RESAMPLES,
        help="bootstrap resamples (default: 1000)",
    )
    parser.add_argument(
        "--bootstrap-seed",
        type=int,
        default=BOOTSTRAP_SEED,
        help="fixed bootstrap seed (default: 20251201)",
    )
    parser.add_argument(
        "--alpha",
        type=float,
        default=ALPHA,
        help="significance level for Holm-Bonferroni (default: 0.05)",
    )
    parser.add_argument(
        "--fpr-config",
        choices=CONFIGURATIONS,
        default=FULL_CONFIG,
        help="configuration supplying negative-stream decisions",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the CLI and returns a process exit code."""
    args = build_parser().parse_args(argv)
    try:
        run_evaluation(
            args.predictions,
            args.output_dir,
            negative_hours=args.negative_hours,
            onsets_path=args.onsets,
            refractory_seconds=args.refractory_seconds,
            detection_tolerance_seconds=args.detection_tolerance_seconds,
            bootstrap_resamples=args.bootstrap_resamples,
            bootstrap_seed=args.bootstrap_seed,
            alpha=args.alpha,
            fpr_config=args.fpr_config,
            command="python3 " + " ".join([os.path.basename(sys.argv[0]), *map(str, argv or sys.argv[1:])]),
        )
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote evaluation outputs to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
