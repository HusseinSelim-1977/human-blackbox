"""Weighted, confidence-gated fusion of per-modality detector scores.

Implements the ``FusionStrategy`` contract from ``docs/CONTRACTS.md`` plus the
context-aware fusion, temporal persistence, Stage-2 gate logging, budget
monitoring and thermal guard required by the safety review. Every policy value
is supplied by configuration; no measured hardware value is asserted here.
"""

from __future__ import annotations

from math import isfinite
from typing import Any, Dict, List, Optional, Set, Tuple

from modules.modality_types import (
    AUDIO,
    EMERGENCY,
    FUSION,
    INDETERMINATE,
    MOTION,
    NORMAL,
    VISION,
    ModalityScore,
)

DEFAULT_WEIGHTS = {"AUDIO": 0.35, "MOTION": 0.40, "VISION": 0.25}
DEFAULT_THRESHOLD = 0.65
DEFAULT_MIN_CONFIDENCE = 0.30
DEFAULT_REQUIRE_TWO = True
DEFAULT_TEMPORAL_WINDOW = 0.30  # seconds to consider for temporal coherence
DEFAULT_TEMPORAL_PRECEDENCE = 0.15  # motion must precede audio by this much
DEFAULT_Z_SCORE_BOOST = 0.25  # max relative boost per 1 sigma of ambient deviation
DEFAULT_Z_SCORE_CAP = 3.0  # cap on the averaged |z| used for the boost
DEFAULT_PERSISTENCE_MS = 1_500.0  # Stage-2 evidence must be sustained this long
DEFAULT_PERSISTENCE_ALPHA = 0.3  # EMA smoothing when persistence v1 is active
DEFAULT_POCKET_LUX = 5.0  # at or below this, vision is zero-weighted (dark)
POCKET_STATES = {
    "POCKET", "POCKETED", "IN_POCKET", "OCCLUDED", "OCCLUSION",
    "COVERED", "BLOCKED",
}
MIN_FUSION_MODALITIES = 2
FORMULA = "S_fused = (w_a*p_a + w_m*p_m + w_v_tilde*p_v)/(w_a+w_m+w_v_tilde)"


def _fusion_section(config: object) -> dict:
    """Accept either a full system config or a bare fusion sub-config."""
    if not isinstance(config, dict):
        return {}
    section = config.get("fusion")
    return section if isinstance(section, dict) else config


def _named_section(config: object, name: str) -> dict:
    """Read a named sub-config from either config shape."""
    section = _fusion_section(config).get(name)
    return section if isinstance(section, dict) else {}


def _finite(value: object, default: Optional[float] = None) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if isfinite(number) else default


def _clamp01(value: object, default: float = 0.0) -> float:
    """Coerce to float and clamp into [0.0, 1.0]."""
    number = _finite(value, default)
    return max(0.0, min(1.0, number))


def _positive_float(value: object, default: float) -> float:
    number = _finite(value, default)
    return max(0.0, number)


def _stat(value: Any, key: str) -> float:
    """Read ``key`` from a stat dict, or treat the value as the number itself."""
    if isinstance(value, dict):
        value = value.get(key, 0.0)
    return _finite(value, 0.0) or 0.0


def _compute_agreement(effective_scores: List[float]) -> float:
    """1.0 when the top two scores agree, 0.5 when they contradict."""
    if len(effective_scores) == 0:
        return 0.0
    if len(effective_scores) == 1:
        return 1.0
    ordered = sorted(effective_scores, reverse=True)
    return 1.0 if abs(ordered[0] - ordered[1]) < 0.15 else 0.5


def _lookup_modality(table: object, modality: str) -> dict:
    """Case-insensitive lookup of a modality entry in an ambient stats table."""
    if not isinstance(table, dict):
        return {}
    entry = table.get(modality)
    if entry is None:
        entry = table.get(modality.lower())
    return entry if isinstance(entry, dict) else {}


def _ambient_features(cfg: dict) -> Dict[str, List[str]]:
    """Resolve per-modality ambient feature lists from either config shape."""
    explicit = cfg.get("ambient_features")
    if isinstance(explicit, dict) and explicit:
        return explicit
    baselines = cfg.get("ambient_baselines")
    if not isinstance(baselines, dict):
        return {}
    per_modality = baselines.get("per_modality")
    if not isinstance(per_modality, dict):
        return {}
    resolved: Dict[str, List[str]] = {}
    for modality, spec in per_modality.items():
        features = spec.get("features") if isinstance(spec, dict) else None
        if isinstance(features, list) and features:
            resolved[str(modality).upper()] = [str(f) for f in features]
    return resolved


def _apply_ambient_boost(
    selected: Dict[str, Tuple[ModalityScore, float]],
    cfg: dict,
    mean_table: object,
    std_table: object,
) -> Dict[str, float]:
    """Boost effective scores that deviate strongly from ambient baselines.

    Returns the applied per-modality boost factors (empty when inactive).
    The boost is a no-op unless runtime ``ambient_mean``/``ambient_std`` stats
    are supplied; the repository config only declares which features to track.
    """
    if not isinstance(cfg, dict):
        return {}
    features = _ambient_features(cfg) or {}
    if not features or not isinstance(mean_table, dict) or not isinstance(std_table, dict):
        return {}

    strength = _positive_float(cfg.get("z_score_boost"), DEFAULT_Z_SCORE_BOOST)
    cap = _positive_float(cfg.get("z_score_cap"), DEFAULT_Z_SCORE_CAP)
    boosts: Dict[str, float] = {}

    for modality, (item, effective) in selected.items():
        mod_features = features.get(modality, [])
        mod_mean = _lookup_modality(mean_table, modality)
        mod_std = _lookup_modality(std_table, modality)
        z_values: List[float] = []
        for feat in mod_features:
            if feat not in mod_mean or feat not in mod_std:
                continue
            raw = item.raw_features.get(feat)
            if raw is None:
                continue
            raw_val = _finite(raw)
            if raw_val is None:
                continue
            std = _stat(mod_std[feat], "std")
            if std <= 0:
                continue
            z_values.append(abs((raw_val - _stat(mod_mean[feat], "mean")) / std))
        if not z_values:
            continue
        avg_z = min(sum(z_values) / len(z_values), cap)
        factor = 1.0 + strength * avg_z
        selected[modality] = (item, _clamp01(effective * factor))
        boosts[modality] = factor
    return boosts


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    number = _finite(value)
    if number is not None:
        return number != 0.0
    if isinstance(value, str):
        return value.strip().upper() in {
            "1", "TRUE", "YES", "OCCLUDED", "OCCLUSION",
            "LOW_LIGHT", "THERMAL_EXCURSION", "NEAR", "INDOOR",
        }
    return False


def _context_sources(
    context: object,
    item: Optional[ModalityScore],
    config: object,
) -> List[dict]:
    cfg = _fusion_section(config)
    configured = _named_section(config, "context")
    tags = item.context_tags if isinstance(item, ModalityScore) else {}
    raw = item.raw_features if isinstance(item, ModalityScore) else {}
    nested = raw.get("context_tags") if isinstance(raw, dict) else {}
    return [
        context if isinstance(context, dict) else {},
        tags if isinstance(tags, dict) else {},
        nested if isinstance(nested, dict) else {},
        raw if isinstance(raw, dict) else {},
        configured,
        cfg,
    ]


def _context_lookup(
    context: object,
    item: Optional[ModalityScore],
    config: object,
    keys: Tuple[str, ...],
) -> Any:
    for source in _context_sources(context, item, config):
        for key in keys:
            if key in source:
                return source[key]
    return None


def resolve_context(
    context: object,
    item: Optional[ModalityScore],
    config: object,
) -> dict:
    """Return privacy-safe context flags; never raw frames/audio/IMU samples."""
    cfg_ctx = _named_section(config, "context")
    lux_raw = _context_lookup(context, item, config, ("lux", "ambient_light_lux", "light_lux"))
    lux = _finite(lux_raw)
    occluded = _as_bool(_context_lookup(context, item, config, ("occluded", "occlusion")))
    temp_raw = _context_lookup(context, item, config, ("temperature", "temperature_c"))
    temperature = _finite(temp_raw)
    thermal_flag = _as_bool(
        _context_lookup(context, item, config, ("thermal_excursion", "thermal_context"))
    )
    proximity = _context_lookup(context, item, config, ("proximity", "proximity_state"))
    tau_pre = _finite(_context_lookup(context, item, config, ("tau_pre", "temporal_precedence")))
    return {
        "lux": lux,
        "occluded": occluded,
        "proximity": proximity,
        "tau_pre": tau_pre,
        "temperature": temperature,
        "thermal_excursion": thermal_flag,
        # Configured context thresholds are replay metadata, not measurements.
        "lux_min": _positive_float(cfg_ctx.get("lux_min"), DEFAULT_POCKET_LUX),
    }


def _validation_reason(item: object, weights: dict) -> Optional[str]:
    """Reject malformed or INDETERMINATE modality scores before fusion."""
    if not isinstance(item, ModalityScore):
        return "not_a_modality_score"
    modality = str(item.modality_type).upper()
    if modality not in weights:
        return None  # unknown modalities are simply outside the fusion contract
    decision = str(item.decision).upper()
    if decision == INDETERMINATE:
        return "indeterminate_decision"
    if decision not in {EMERGENCY, NORMAL}:
        return "invalid_decision"
    score = _finite(item.score)
    confidence = _finite(item.confidence)
    timestamp = _finite(item.timestamp)
    if score is None or not 0.0 <= score <= 1.0:
        return "invalid_score"
    if confidence is None or not 0.0 <= confidence <= 1.0:
        return "invalid_confidence"
    if timestamp is None:
        return "invalid_timestamp"
    normalized = _finite(getattr(item, "normalized_score", 1.0), 1.0)
    if normalized is None or normalized <= 0.0:
        return "invalid_normalized_score"
    raw = item.raw_features if isinstance(item.raw_features, dict) else {}
    if _as_bool(raw.get("malformed")):
        return "malformed_raw_features"
    if str(raw.get("quality", "")).upper() in {"INVALID", "INDETERMINATE"}:
        return "indeterminate_quality"
    return None


def _persistence_enabled(config: object) -> bool:
    """Read the default-OFF ``temporal_persistence_v1`` rollout flag.

    Accepts ``fusion.temporal_persistence_v1``, ``fusion.temporal.persistence_v1``
    or a top-level ``temporal_persistence_v1``. When absent the legacy path runs
    unchanged (byte-identical output).
    """
    if not isinstance(config, dict):
        return False
    fusion = _fusion_section(config)
    temporal = _named_section(config, "temporal")
    for value in (
        fusion.get("temporal_persistence_v1"),
        temporal.get("persistence_v1"),
        config.get("temporal_persistence_v1"),
    ):
        if value is not None:
            return _as_bool(value)
    return False


def _proximity_pocketed(proximity: object) -> bool:
    """True when proximity state indicates pocketed or occluded camera view."""
    if isinstance(proximity, str):
        return proximity.strip().upper().replace(" ", "_") in POCKET_STATES
    if isinstance(proximity, dict):
        for key in ("state", "status", "proximity", "pocketed", "occluded"):
            value = proximity.get(key)
            if isinstance(value, bool) and value and key in {"pocketed", "occluded"}:
                return True
            if isinstance(value, str) and _proximity_pocketed(value):
                return True
        return False
    return False


class ThermalGuard:
    """Thermal context guard: temperature alone is never evidence of emergencies.

    A configured excursion, or a caller-supplied thermal context flag, makes
    motion-only evidence ineligible. The configured motion factor may suppress
    it completely (0) or down-weight it; the reason is returned for audit.
    """

    def __init__(self, config: object = None):
        self.config = config if isinstance(config, dict) else {}
        cfg = _named_section(config, "thermal")
        global_thresholds = self.config.get("emergency_thresholds")
        global_thresholds = global_thresholds if isinstance(global_thresholds, dict) else {}
        self.temperature_high = _finite(
            cfg.get("temperature_high", global_thresholds.get("temperature_high"))
        )
        self.temperature_low = _finite(
            cfg.get("temperature_low", global_thresholds.get("temperature_low"))
        )
        self.motion_factor = _clamp01(cfg.get("motion_weight_factor", 0.0))

    def evaluate(self, modalities: Set[str], context: dict) -> dict:
        temperature = context.get("temperature")
        excursion = bool(context.get("thermal_excursion"))
        reason = "thermal_context_flag" if excursion else ""
        if not excursion and temperature is not None:
            if self.temperature_high is not None and temperature >= self.temperature_high:
                excursion = True
                reason = "temperature_above_configured_high"
            elif self.temperature_low is not None and temperature <= self.temperature_low:
                excursion = True
                reason = "temperature_below_configured_low"
        motion_only = modalities == {MOTION}
        factor = self.motion_factor if excursion and motion_only else 1.0
        if factor < 1.0:
            reason = f"{reason or 'thermal_excursion'}:motion_only_down_weighted"
        return {
            "thermal_excursion": excursion,
            "motion_only": motion_only,
            "motion_weight_factor": factor,
            "suppression_reason": reason,
        }


class Stage2Gate:
    """Replayable Stage-2 conjunction gate (tau_pre AND lux AND proximity)."""

    def __init__(self, config: object = None):
        cfg = _named_section(config, "stage2")
        ctx = _named_section(config, "context")
        fusion = _fusion_section(config)
        self.tau_pre_min = _positive_float(
            cfg.get("tau_pre_min", fusion.get("temporal_precedence", 0.0)), 0.0
        )
        self.lux_min = _positive_float(cfg.get("lux_min", ctx.get("lux_min", 5.0)), 5.0)
        self.proximity_required = bool(cfg.get("proximity_required", True))
        self.proximity_max_distance = _positive_float(
            cfg.get("proximity_max_distance", 2.0), 2.0
        )
        temporal = _named_section(config, "temporal")
        self.persistence_enabled = _persistence_enabled(config)
        self.persistence_ms = _positive_float(
            cfg.get(
                "persistence_ms",
                temporal.get("persistence_ms", DEFAULT_PERSISTENCE_MS),
            ),
            DEFAULT_PERSISTENCE_MS,
        )
        self.max_gap_ms = _positive_float(
            temporal.get("max_gap_ms", cfg.get("max_gap_ms", 500.0)), 500.0
        )
        self._streak_start: Optional[float] = None
        self._last_timestamp: Optional[float] = None
        self.trace: List[dict] = []

    def reset(self) -> None:
        """Clear the Stage-2 persistence streak (caller timestamps only)."""
        self._streak_start = None
        self._last_timestamp = None

    @staticmethod
    def _proximity_ok(proximity: object, config: "Stage2Gate") -> bool:
        if not config.proximity_required:
            return True
        if isinstance(proximity, bool):
            return proximity
        if isinstance(proximity, (int, float)):
            value = _finite(proximity)
            return value is not None and 0.0 <= value <= config.proximity_max_distance
        if isinstance(proximity, str):
            return proximity.strip().upper() in {"NEAR", "INDOOR", "PRESENT", "TRUE"}
        return False

    def evaluate(
        self,
        tau_pre: object = None,
        lux: object = None,
        proximity: object = None,
        timestamp_ms: object = None,
    ) -> dict:
        tau = _finite(tau_pre)
        light = _finite(lux)
        tau_ok = (tau >= self.tau_pre_min) if tau is not None else self.tau_pre_min <= 0.0
        lux_ok = (light >= self.lux_min) if light is not None else self.lux_min <= 0.0
        proximity_ok = self._proximity_ok(proximity, self)
        conjunction = tau_ok and lux_ok and proximity_ok
        missing = []
        if not tau_ok:
            missing.append("tau_pre")
        if not lux_ok:
            missing.append("lux")
        if not proximity_ok:
            missing.append("proximity")
        if not self.persistence_enabled:
            record = {
                "tau_pre": tau,
                "lux": light,
                "proximity": proximity,
                "tau_pre_ok": tau_ok,
                "lux_ok": lux_ok,
                "proximity_ok": proximity_ok,
                "conjunction": conjunction,
                "reason": "gate_passed" if conjunction else "gate_failed:" + ",".join(missing),
            }
            self.trace.append(dict(record))
            return dict(record)

        # Persistence v1: the tau_pre-positive evidence must be continuous for
        # at least persistence_ms before Stage 2 may trigger. Only caller
        # timestamps are used; gaps and below-threshold samples reset the timer.
        time_ms = _finite(timestamp_ms)
        gap_ms: Optional[float] = None
        streak_ms = 0.0
        persistence_ok = False
        if time_ms is None:
            self.reset()
            gate_reason = "invalid_timestamp"
        elif not tau_ok:
            self._streak_start = None
            self._last_timestamp = time_ms
            gate_reason = "tau_pre_below_threshold"
        else:
            if self._last_timestamp is not None:
                gap_ms = time_ms - self._last_timestamp
            if (
                self._streak_start is None
                or gap_ms is None
                or gap_ms < 0
                or gap_ms > self.max_gap_ms
            ):
                self._streak_start = time_ms
            self._last_timestamp = time_ms
            streak_ms = max(0.0, time_ms - self._streak_start)
            persistence_ok = streak_ms >= self.persistence_ms
            if not persistence_ok:
                gate_reason = "persistence_pending"
            elif missing:
                gate_reason = "persistence_satisfied_but_gate_failed:" + ",".join(missing)
            else:
                gate_reason = "gate_passed"
        triggered = bool(conjunction and persistence_ok)
        record = {
            "tau_pre": tau,
            "lux": light,
            "proximity": proximity,
            "tau_pre_ok": tau_ok,
            "lux_ok": lux_ok,
            "proximity_ok": proximity_ok,
            "conjunction": conjunction,
            "reason": gate_reason,
            "gate_reason": gate_reason,
            "persistence_ms": self.persistence_ms,
            "streak_ms": streak_ms,
            "gap_ms": gap_ms,
            "persistence_ok": persistence_ok,
            "triggered": triggered,
            "trigger_state": "stage2_triggered" if triggered else "stage2_blocked",
        }
        self.trace.append(dict(record))
        return dict(record)

    def replay(self) -> List[dict]:
        """Return an immutable-by-copy replay of every recorded gate decision."""
        return [dict(record) for record in self.trace]


class TemporalGate:
    """EMA smoothing plus real-time persistence before any alert is staged.

    The streak uses caller-supplied timestamps only (never the wall clock). It
    resets on any sample below the configured threshold and on any gap larger
    than the configured maximum sampling gap. Alerting also requires at least
    two modalities; the fused score alone is not sufficient.
    """

    def __init__(self, config: object = None):
        cfg = _fusion_section(config)
        temporal = _named_section(config, "temporal")
        self.persistence_enabled = _persistence_enabled(config)
        self.alert_threshold = _positive_float(cfg.get("threshold"), DEFAULT_THRESHOLD)
        default_alpha = DEFAULT_PERSISTENCE_ALPHA if self.persistence_enabled else 1.0
        self.alpha = _finite(temporal.get("ema_alpha"), default_alpha)
        if self.alpha is None or not 0.0 < self.alpha <= 1.0:
            raise ValueError("ema_alpha must be in (0, 1]")
        self.confirmation_ms = _positive_float(temporal.get("confirmation_ms"), 1_500.0)
        if self.confirmation_ms <= 0:
            raise ValueError("confirmation_ms must be positive")
        self.max_gap_ms = _positive_float(temporal.get("max_gap_ms"), 500.0)
        self._ema: Optional[float] = None
        self._streak_start: Optional[float] = None
        self._last_timestamp: Optional[float] = None
        self.trace: List[dict] = []

    def reset(self) -> None:
        self._ema = None
        self._streak_start = None
        self._last_timestamp = None

    def submit(
        self,
        score: object,
        timestamp: object,
        modalities: int = 0,
        valid: bool = True,
    ) -> dict:
        value = _finite(score)
        time_ms = _finite(timestamp)
        reason = ""
        if not valid or value is None or not 0.0 <= value <= 1.0:
            reason = "rejected_sample"
        elif time_ms is None:
            reason = "invalid_timestamp"
        elif modalities < MIN_FUSION_MODALITIES:
            reason = "single_modality_never_alerts"
        if reason:
            self.reset()
            record = {
                "raw_score": value,
                "ema_score": self._ema if self._ema is not None else value,  # Use EMA when available, else raw score
                "timestamp_ms": time_ms,
                "modalities": modalities,
                "streak_ms": 0.0,
                "alert": False,
                "gate_reason": reason,
            }
            if self.persistence_enabled:
                record["gate_signal"] = value
                record["raw_signal_gate"] = True
            self.trace.append(dict(record))
            return dict(record)

        self._ema = value if self._ema is None else self.alpha * value + (1.0 - self.alpha) * self._ema
        # Persistence v1 gates on the raw signal so a single spike cannot pass;
        # the EMA is reported for smoothing/trend only.
        signal = value if self.persistence_enabled else self._ema
        high = signal >= self.alert_threshold
        gap_ms = None
        if high:
            if self._last_timestamp is not None:
                gap_ms = time_ms - self._last_timestamp
            if self._streak_start is None or gap_ms is None or gap_ms > self.max_gap_ms:
                self._streak_start = time_ms
            streak_ms = max(0.0, time_ms - self._streak_start)
            alert = streak_ms >= self.confirmation_ms
            reason = "confirmed" if alert else "pending_persistence"
        else:
            self._streak_start = None
            streak_ms = 0.0
            alert = False
            reason = "below_threshold"
        self._last_timestamp = time_ms
        record = {
            "raw_score": value,
            "ema_score": self._ema if self._ema is not None else value,  # Use EMA when available, else raw score
            "timestamp_ms": time_ms,
            "modalities": modalities,
            "gap_ms": gap_ms,
            "streak_ms": streak_ms,
            "alert": alert,
            "gate_reason": reason,
            "ema_alpha": self.alpha,
            "confirmation_ms": self.confirmation_ms,
        }
        if self.persistence_enabled:
            record["gate_signal"] = signal
            record["raw_signal_gate"] = True
            record["persistence_v1"] = True
        self.trace.append(dict(record))
        return dict(record)

    def replay(self) -> List[dict]:
        return [dict(record) for record in self.trace]


class BudgetMonitor:
    """Stage-1 latency monitor against an operator-supplied budget.

    No budget value is invented or claimed as measured: when the operator has
    not supplied one the report is explicitly unspecified. Overruns degrade
    non-safety-critical work (ambient boosts) but never discard alert evidence.
    """

    def __init__(self, config: object = None):
        cfg = _named_section(config, "budget")
        self.budget_ms = _finite(cfg.get("stage1_budget_ms"))
        self.dropped_windows = 0
        self.degraded_windows = 0
        self.observed_windows = 0
        self.trace: List[dict] = []

    def observe(self, latency_ms: object) -> dict:
        latency = _finite(latency_ms)
        if latency is None or latency < 0:
            raise ValueError("latency_ms must be a non-negative finite measurement")
        self.observed_windows += 1
        if self.budget_ms is None:
            degraded = False
            status = "BUDGET_UNSPECIFIED"
        else:
            degraded = latency > self.budget_ms
            status = "OVER_BUDGET" if degraded else "WITHIN_BUDGET"
        if degraded:
            self.degraded_windows += 1
            # Degradation drops only optional work; no fused decision is lost.
            self.dropped_windows += 1
        record = {
            "latency_ms": latency,
            "budget_ms": self.budget_ms,
            "status": status,
            "degraded": degraded,
            "alerts_preserved": True,
            "dropped_windows": self.dropped_windows,
            "degraded_windows": self.degraded_windows,
            "observed_windows": self.observed_windows,
        }
        self.trace.append(dict(record))
        return dict(record)

    def replay(self) -> List[dict]:
        return [dict(record) for record in self.trace]


class FusionStrategy:
    """Combine modality scores using normalised, context-aware weights."""

    def __init__(self, config: dict = None):
        """Initialise the fusion strategy with an optional config.

        Arguments:
            config: a bare fusion sub-config (weights, threshold, etc.) or None
        """
        self.config = config if isinstance(config, dict) and config else {}
        self.trace: List[dict] = []

    def decide(
        self,
        modality_scores: List[ModalityScore],
        config: dict,
        context: object = None,
        skip_ambient_boost: bool = False,
    ) -> ModalityScore:
        """Fuse modality scores into one FUSION decision (never mutates input)."""
        source = config if isinstance(config, dict) and config else self.config
        cfg = _fusion_section(source)
        persistence_mode = _persistence_enabled(source)

        raw_weights = cfg.get("weights")
        if not isinstance(raw_weights, dict):
            raw_weights = {}
        weights = {
            modality: _positive_float(raw_weights.get(modality, default), default)
            for modality, default in DEFAULT_WEIGHTS.items()
        }
        threshold = _positive_float(cfg.get("threshold"), DEFAULT_THRESHOLD)
        min_confidence = _positive_float(
            cfg.get("min_confidence"), DEFAULT_MIN_CONFIDENCE)
        require_two = bool(
            cfg.get("require_two_modalities", DEFAULT_REQUIRE_TWO))
        temporal_window = _positive_float(
            cfg.get("temporal_window"), DEFAULT_TEMPORAL_WINDOW)
        temporal_precedence = _positive_float(
            cfg.get("temporal_precedence"), DEFAULT_TEMPORAL_PRECEDENCE)

        latest_timestamp = 0.0
        selected: Dict[str, Tuple[ModalityScore, float]] = {}
        event_start: Dict[str, float] = {}
        event_end: Dict[str, float] = {}
        rejected: List[dict] = []

        for item in modality_scores or []:
            if isinstance(item, ModalityScore) and str(item.modality_type).upper() not in weights:
                continue  # unknown modalities are outside the fusion contract
            reason = _validation_reason(item, weights)
            if reason is not None:
                modality = str(getattr(item, "modality_type", "UNKNOWN")).upper()
                if modality in weights:
                    rejected.append({"modality": modality, "reason": reason})
                continue
            ts = float(item.timestamp)
            latest_timestamp = max(latest_timestamp, ts)
            modality = str(item.modality_type).upper()
            score = _clamp01(item.score)
            confidence = _clamp01(item.confidence)
            # ASSUMPTION: scores below min_confidence are down-weighted by
            # their own confidence (effective = score * confidence); trusted
            # scores keep their score unchanged.
            effective = (score if confidence >= min_confidence
                         else score * confidence)
            previous = selected.get(modality)
            # ASSUMPTION: duplicate modality entries are deduplicated by
            # keeping the highest effective score (first one on a tie).
            if previous is None or effective > previous[1]:
                selected[modality] = (item, effective)
                if modality not in event_start or ts < event_start[modality]:
                    event_start[modality] = ts
                event_end[modality] = ts

        # Ambient normalization: optional, and skipped when the budget monitor
        # reports degradation (see FusionSession).
        source_cfg = config if isinstance(config, dict) else self.config
        mean_table = cfg.get("ambient_mean") or (
            source_cfg.get("ambient_mean") if isinstance(source_cfg, dict) else None
        )
        std_table = cfg.get("ambient_std") or (
            source_cfg.get("ambient_std") if isinstance(source_cfg, dict) else None
        )
        ambient_boosts = ({}
                          if skip_ambient_boost
                          else _apply_ambient_boost(selected, cfg, mean_table, std_table))

        first = next(iter(selected.values()))[0] if selected else None
        ctx = resolve_context(context, first, source)
        thermal_audit = ThermalGuard(source).evaluate(set(selected), ctx)
        suppression_reasons: List[str] = []
        vision_zero_reasons: List[str] = []
        if persistence_mode:
            # Persistence v1: dark (lux <= lux_min) or pocketed/occluded context
            # zero-weights vision outright; other modalities still evaluate.
            if ctx["occluded"]:
                vision_zero_reasons.append("occlusion")
            if _proximity_pocketed(ctx["proximity"]):
                ctx["pocketed"] = True
                vision_zero_reasons.append("proximity_pocketed")
            if ctx["lux"] is not None and ctx["lux"] <= ctx["lux_min"]:
                vision_zero_reasons.append("low_light")
            for zero_reason in vision_zero_reasons:
                if zero_reason not in suppression_reasons:
                    suppression_reasons.append(zero_reason)
            ctx["low_light"] = "low_light" in vision_zero_reasons
            ctx["vision_zero_weight_reason"] = ",".join(vision_zero_reasons)
            ctx["vision_zero_weighted"] = bool(vision_zero_reasons)
        else:
            if ctx["occluded"]:
                suppression_reasons.append("occlusion")
            if ctx["lux"] is not None and ctx["lux"] < ctx["lux_min"]:
                suppression_reasons.append("low_light")
            if suppression_reasons:
                ctx["low_light"] = "low_light" in suppression_reasons
            else:
                ctx["low_light"] = False
        if thermal_audit["suppression_reason"]:
            suppression_reasons.append(thermal_audit["suppression_reason"])
        if len(selected) == 1 and selected:
            suppression_reasons.append("single_modality_never_alerts")

        # Exact context-aware formula: vision is zeroed on occlusion/low light,
        # motion may be down-weighted by the thermal guard, then renormalised.
        weights_tilde = {modality: weights[modality] for modality in selected}
        if persistence_mode:
            if vision_zero_reasons and VISION in weights_tilde:
                weights_tilde[VISION] = 0.0
        elif suppression_reasons and VISION in weights_tilde:
            if ctx["occluded"] or ctx["low_light"]:
                weights_tilde[VISION] = 0.0
        if thermal_audit["motion_weight_factor"] < 1.0 and MOTION in weights_tilde:
            weights_tilde[MOTION] *= thermal_audit["motion_weight_factor"]
        weight_sum = sum(weights_tilde.values())
        fail_closed = not (weight_sum > 0.0 and isfinite(weight_sum))
        if fail_closed:
            suppression_reasons.append("zero_total_weight_fail_closed")

        weighted_score = 0.0
        if not fail_closed:
            for modality, (_item, effective) in selected.items():
                weighted_score += weights_tilde[modality] * effective
            weighted_score /= weight_sum

        effective_weights = {
            modality: (weight / weight_sum if not fail_closed else 0.0)
            for modality, weight in weights_tilde.items()
        }

        # Temporal coherence: all modalities within one window and motion
        # leading audio by at least the precedence interval is a strong signal.
        temporal_coherence = 0.0
        if len(selected) > 1:
            span = max(event_end.values()) - min(event_start.values())
            if span <= temporal_window:
                temporal_coherence = 1.0
                if (MOTION in selected and AUDIO in selected
                        and temporal_precedence > 0):
                    lead = event_start.get(AUDIO, 0.0) - event_start.get(MOTION, 0.0)
                    if lead < -temporal_precedence:
                        temporal_coherence = 0.5
            else:
                temporal_coherence = 0.5

        if len(selected) == 0 or fail_closed:
            decision = INDETERMINATE
        elif weighted_score >= threshold and len(selected) >= MIN_FUSION_MODALITIES:
            decision = EMERGENCY
        else:
            decision = NORMAL
        if require_two and len(selected) < MIN_FUSION_MODALITIES and decision == EMERGENCY:
            decision = NORMAL

        duration_span = (
            max(event_end.values()) - min(event_start.values())
            if event_start and event_end else 0.0
        )
        audit = {
            "formula": FORMULA,
            "weights": dict(weights),
            "weights_tilde": dict(weights_tilde),
            "effective_weights": dict(effective_weights),
            "weight_sum": weight_sum,
            "suppression_reasons": list(suppression_reasons),
            "context": ctx,
            "thermal": thermal_audit,
            "rejected_modalities": rejected,
            "fail_closed": fail_closed,
        }
        self.trace.append({
            "decision": decision,
            "score": weighted_score,
            "timestamp": latest_timestamp,
            "audit": audit,
        })

        result_dict = {
            "per_modality": {
                mod: {"effective_score": effective}
                for mod, (_item, effective) in selected.items()
            },
            "weights_used": dict(effective_weights),
            "weighted_score": weighted_score,
            "threshold": threshold,
            "modalities_count": len(selected),
            "agreement": _compute_agreement([e for _i, e in selected.values()]),
            "event_start": event_start,
            "event_end": event_end,
            "duration_span": duration_span,
            "temporal_coherence": temporal_coherence,
            "fusion_audit": audit,
        }
        if ambient_boosts:
            result_dict["ambient_boosts"] = ambient_boosts

        return ModalityScore(
            score=weighted_score,
            confidence=weighted_score,
            timestamp=latest_timestamp,
            modality_type=FUSION,
            raw_features=result_dict,
            decision=decision,
        )

    def replay(self) -> List[dict]:
        """Replayable, evidence-free audit of every fusion decision."""
        import copy
        return copy.deepcopy(self.trace)


class FusionSession:
    """Composes fusion, temporal persistence, Stage-2 gating and budget logging."""

    def __init__(self, config: object = None):
        self.config = config if isinstance(config, dict) else {}
        self.strategy = FusionStrategy(self.config)
        self.temporal = TemporalGate(self.config)
        self.stage2 = Stage2Gate(self.config)
        self.budget = BudgetMonitor(self.config)
        self.trace: List[dict] = []

    def decide(
        self,
        scores: List[ModalityScore],
        timestamp_ms: float,
        context: object = None,
        stage1_latency_ms: object = None,
    ) -> dict:
        budget = None
        if stage1_latency_ms is not None:
            budget = self.budget.observe(stage1_latency_ms)
        fusion = self.strategy.decide(
            scores, self.config, context,
            skip_ambient_boost=bool(budget and budget["degraded"]),
        )
        audit = fusion.raw_features["fusion_audit"]
        gate = self.temporal.submit(
            fusion.score, timestamp_ms,
            modalities=fusion.raw_features["modalities_count"],
            valid=fusion.decision != INDETERMINATE and not audit["rejected_modalities"],
        )
        ctx = audit["context"]
        stage2 = self.stage2.evaluate(
            tau_pre=ctx.get("tau_pre"), lux=ctx.get("lux"),
            proximity=ctx.get("proximity"), timestamp_ms=timestamp_ms,
        )
        if budget and budget["degraded"]:
            fusion.raw_features.pop("ambient_boosts", None)
        # Persistence v1 exposes ``triggered`` (sustained Stage 2); the legacy
        # path falls back to the instantaneous conjunction unchanged.
        stage2_trigger = bool(stage2.get("triggered", stage2["conjunction"]))
        decision = {
            "fusion": fusion,
            "gate": gate,
            "stage2": stage2,
            "budget": budget,
            "alert": bool(gate["alert"] and stage2_trigger),
        }
        self.trace.append({
            "timestamp_ms": timestamp_ms,
            "score": fusion.score,
            "decision": fusion.decision,
            "gate": dict(gate),
            "stage2": dict(stage2),
            "budget": dict(budget) if budget else None,
            "alert": decision["alert"],
        })
        return decision

    def replay(self) -> List[dict]:
        import copy
        return copy.deepcopy(self.trace)
