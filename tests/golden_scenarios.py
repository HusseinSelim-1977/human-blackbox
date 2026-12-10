"""Deterministic scenarios shared by the golden-fixture generator and its test.

These encode the *current* legacy fusion behaviour (commit 49d24cd), not a claim
that the behaviour is correct. Known defects such as D2 live on the Kotlin side;
the Python mirror captured here is the reference the later P1 tasks must not
change silently.

No randomness, no wall clock: every timestamp is supplied by the scenario.
"""

from __future__ import annotations

from typing import Any, Dict, List

from modules.fusion import FusionSession
from modules.modality_types import AUDIO, MOTION, VISION, ModalityScore


def _s(modality: str, score: float, confidence: float = 0.9) -> ModalityScore:
    return ModalityScore(
        score=score,
        confidence=confidence,
        modality_type=modality,
    )


# Each step is (timestamp_ms, scores, context). Context stays None for the
# frozen scenarios so the fixture does not depend on ambient baselines.
SCENARIOS: Dict[str, List[Dict[str, Any]]] = {
    "quiet": [
        {"t_ms": 0.0, "scores": [_s(AUDIO, 0.10), _s(MOTION, 0.05), _s(VISION, 0.05)]},
        {"t_ms": 500.0, "scores": [_s(AUDIO, 0.10), _s(MOTION, 0.05), _s(VISION, 0.05)]},
        {"t_ms": 1000.0, "scores": [_s(AUDIO, 0.10), _s(MOTION, 0.05), _s(VISION, 0.05)]},
    ],
    "audio_motion_escalation": [
        {"t_ms": float(t), "scores": [_s(AUDIO, 0.80), _s(MOTION, 0.90)]}
        for t in range(0, 2500, 500)
    ],
    "three_modalities": [
        {"t_ms": float(t), "scores": [_s(AUDIO, 0.70), _s(MOTION, 0.75), _s(VISION, 0.60)]}
        for t in range(0, 2000, 500)
    ],
    "single_modality_never_alerts": [
        {"t_ms": float(t), "scores": [_s(AUDIO, 0.99)]} for t in range(0, 3500, 500)
    ],
    "gap_resets_streak": [
        {"t_ms": 0.0, "scores": [_s(AUDIO, 0.90), _s(MOTION, 0.90)]},
        {"t_ms": 500.0, "scores": [_s(AUDIO, 0.90), _s(MOTION, 0.90)]},
        # 2000 ms gap exceeds the documented 500 ms max_gap_ms, so the streak
        # must restart here instead of confirming.
        {"t_ms": 2500.0, "scores": [_s(AUDIO, 0.90), _s(MOTION, 0.90)]},
    ],
    "low_confidence_rejected": [
        {"t_ms": float(t), "scores": [_s(AUDIO, 0.95, confidence=0.10), _s(MOTION, 0.95, confidence=0.10)]}
        for t in range(0, 2000, 500)
    ],
}


def _record(decision: Dict[str, Any]) -> Dict[str, Any]:
    fusion = decision["fusion"]
    gate = decision["gate"]
    stage2 = decision["stage2"]
    return {
        "fusion_score": fusion.score,
        "fusion_confidence": fusion.confidence,
        "fusion_decision": fusion.decision,
        "gate_streak_ms": gate["streak_ms"],
        "gate_alert": gate["alert"],
        "gate_reason": gate["gate_reason"],
        "stage2_conjunction": stage2["conjunction"],
        "alert": decision["alert"],
    }


def run_scenario(name: str) -> List[Dict[str, Any]]:
    """Run one named scenario through a fresh FusionSession."""
    session = FusionSession({})
    return [_record(session.decide(step["scores"], step["t_ms"])) for step in SCENARIOS[name]]
