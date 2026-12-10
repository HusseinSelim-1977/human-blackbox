"""Tests for ``temporal_persistence_v1`` Stage-2 persistence and context gating.

The flag is default-OFF: every persistence path must leave the legacy output
byte-identical when it is absent or false.
"""

import pytest

from modules.fusion import FusionSession, FusionStrategy, TemporalGate
from modules.modality_types import (
    AUDIO,
    EMERGENCY,
    MOTION,
    NORMAL,
    VISION,
    ModalityScore,
)

ENABLED_CONFIG = {
    "fusion": {
        "weights": {"AUDIO": 0.35, "MOTION": 0.40, "VISION": 0.25},
        "threshold": 0.70,
        "min_confidence": 0.30,
        "require_two_modalities": True,
        "temporal_persistence_v1": True,
        "temporal": {
            "ema_alpha": 0.3,
            "confirmation_ms": 1500,
            "max_gap_ms": 500,
            "persistence_ms": 1500,
        },
        "stage2": {
            "tau_pre_min": 0.0,
            "lux_min": 5.0,
            "proximity_required": True,
        },
    }
}

CONTEXT = {"tau_pre": 0.20, "lux": 50.0, "proximity": "NEAR"}

LEGACY_CONFIG = {
    "fusion": {
        "weights": {"AUDIO": 0.35, "MOTION": 0.40, "VISION": 0.25},
        "threshold": 0.65,
        "min_confidence": 0.30,
        "require_two_modalities": True,
        "temporal": {"ema_alpha": 1.0, "confirmation_ms": 1500, "max_gap_ms": 500},
        "stage2": {"tau_pre_min": 0.0, "lux_min": 0.0, "proximity_required": False},
    }
}


def high_pair(timestamp, score=0.90):
    return [
        ModalityScore(score, score, EMERGENCY, timestamp, AUDIO, {"source": "test"}),
        ModalityScore(score, score, EMERGENCY, timestamp, MOTION, {"source": "test"}),
    ]


def feed(session, times, context=CONTEXT):
    return [session.decide(high_pair(t), t * 1000, context) for t in times]


def test_persistence_under_1_5s_does_not_trigger_stage2():
    session = FusionSession(ENABLED_CONFIG)
    steps = feed(session, [0.0, 0.5, 1.0, 1.4])
    assert all(not step["alert"] for step in steps)
    last = steps[-1]
    assert last["stage2"]["triggered"] is False
    assert last["stage2"]["persistence_ok"] is False
    assert last["stage2"]["streak_ms"] == pytest.approx(1400)
    assert last["stage2"]["gate_reason"] == "persistence_pending"
    assert last["stage2"]["trigger_state"] == "stage2_blocked"


def test_1_5s_continuous_evidence_triggers_stage2():
    session = FusionSession(ENABLED_CONFIG)
    steps = feed(session, [0.0, 0.5, 1.0, 1.5])
    last = steps[-1]
    assert last["stage2"]["streak_ms"] == pytest.approx(1500)
    assert last["stage2"]["persistence_ok"] is True
    assert last["stage2"]["triggered"] is True
    assert last["stage2"]["gate_reason"] == "gate_passed"
    assert last["stage2"]["trigger_state"] == "stage2_triggered"
    assert last["alert"] is True


def test_gap_over_max_gap_resets_persistence_and_below_threshold_resets():
    session = FusionSession(ENABLED_CONFIG)
    feed(session, [0.0, 0.5, 1.0])
    after_gap = session.decide(high_pair(1.8), 1.8 * 1000, CONTEXT)
    assert after_gap["stage2"]["gap_ms"] == pytest.approx(800)
    assert after_gap["stage2"]["streak_ms"] == 0.0
    assert after_gap["stage2"]["triggered"] is False
    assert after_gap["alert"] is False

    resumed = feed(session, [2.3, 2.8, 3.3])
    assert resumed[-1]["stage2"]["streak_ms"] == pytest.approx(1500)
    assert resumed[-1]["stage2"]["triggered"] is True

    # A below-tau_pre sample breaks the streak even without a timestamp gap.
    session2 = FusionSession(ENABLED_CONFIG)
    feed(session2, [0.0, 0.5, 1.0])
    below = {
        "tau_pre": -0.1, "lux": 50.0, "proximity": "NEAR",
    }
    reset = session2.decide(high_pair(1.1), 1.1 * 1000, below)
    assert reset["stage2"]["streak_ms"] == 0.0
    assert reset["stage2"]["gate_reason"] == "tau_pre_below_threshold"
    assert reset["stage2"]["triggered"] is False


def test_lone_spike_with_ema_does_not_pass_the_gate():
    gate = TemporalGate(ENABLED_CONFIG)
    spike = gate.submit(0.99, 0.0, modalities=2, valid=True)
    rest = gate.submit(0.20, 100.0, modalities=2, valid=True)
    assert spike["alert"] is False
    assert spike["raw_signal_gate"] is True
    assert spike["gate_signal"] == pytest.approx(0.99)
    assert spike["ema_score"] == pytest.approx(0.99)
    assert rest["alert"] is False
    assert rest["gate_signal"] == pytest.approx(0.20)
    # EMA is smoothed at alpha=0.3 but never gates: no confirmation accumulates.
    assert rest["ema_score"] == pytest.approx(0.3 * 0.20 + 0.7 * 0.99)
    assert all(record["alert"] is False for record in gate.replay())

    session = FusionSession(ENABLED_CONFIG)
    session.decide(high_pair(0.0, score=0.95), 0.0, CONTEXT)
    low = [
        ModalityScore(0.20, 0.20, NORMAL, 0.5, AUDIO, {}),
        ModalityScore(0.20, 0.20, NORMAL, 0.5, MOTION, {}),
    ]
    step = session.decide(low, 500.0, CONTEXT)
    assert step["alert"] is False
    assert step["gate"]["gate_reason"] == "below_threshold"


def test_dark_and_pocketed_context_zero_weight_vision_with_reason():
    scores = high_pair(100.0) + [
        ModalityScore(0.90, 0.90, EMERGENCY, 100.0, VISION, {"source": "test"})
    ]
    strategy = FusionStrategy(ENABLED_CONFIG)

    dark = strategy.decide(scores, ENABLED_CONFIG, {"lux": 5.0})
    audit = dark.raw_features["fusion_audit"]
    assert audit["weights_tilde"][VISION] == 0.0
    assert audit["effective_weights"][VISION] == 0.0
    assert audit["context"]["lux"] == pytest.approx(5.0)
    assert audit["context"]["vision_zero_weighted"] is True
    assert "low_light" in audit["context"]["vision_zero_weight_reason"]
    assert "low_light" in audit["suppression_reasons"]
    # Other modalities still evaluate and carry the decision.
    assert audit["weights_tilde"][AUDIO] > 0.0
    assert audit["weights_tilde"][MOTION] > 0.0
    assert dark.raw_features["weighted_score"] == pytest.approx(0.90)
    assert dark.decision == EMERGENCY

    pocketed = strategy.decide(
        scores, ENABLED_CONFIG, {"lux": 100.0, "proximity": "POCKETED"}
    )
    pocket_audit = pocketed.raw_features["fusion_audit"]
    assert pocket_audit["weights_tilde"][VISION] == 0.0
    assert pocket_audit["context"]["pocketed"] is True
    assert "proximity_pocketed" in pocket_audit["context"]["vision_zero_weight_reason"]
    assert "proximity_pocketed" in pocket_audit["suppression_reasons"]
    assert pocketed.raw_features["weights_used"][AUDIO] > 0.0
    assert pocketed.raw_features["weights_used"][MOTION] > 0.0


def test_floor_class_is_not_downgraded_and_single_modality_never_alerts():
    session = FusionSession(ENABLED_CONFIG)
    first = session.decide(high_pair(0.0), 0.0, CONTEXT)
    # Persistence may withhold the alert, but never downgrades the fusion class.
    assert first["fusion"].decision == EMERGENCY
    assert first["alert"] is False

    single = FusionSession(ENABLED_CONFIG)
    steps = [
        single.decide(
            [ModalityScore(0.99, 0.99, EMERGENCY, t, AUDIO, {"source": "test"})],
            t * 1000,
            CONTEXT,
        )
        for t in [0.0, 0.5, 1.0, 1.5, 2.0]
    ]
    assert all(not step["alert"] for step in steps)
    assert all(
        step["gate"]["gate_reason"] == "single_modality_never_alerts"
        for step in steps
    )


def test_flag_off_reproduces_legacy_output_exactly():
    session = FusionSession(LEGACY_CONFIG)
    step = session.decide(high_pair(0.0), 0.0)

    assert step["gate"] == {
        "raw_score": pytest.approx(0.90),
        "ema_score": pytest.approx(0.90),
        "timestamp_ms": 0.0,
        "modalities": 2,
        "gap_ms": None,
        "streak_ms": 0.0,
        "alert": False,
        "gate_reason": "pending_persistence",
        "ema_alpha": 1.0,
        "confirmation_ms": 1500.0,
    }
    assert step["stage2"] == {
        "tau_pre": None,
        "lux": None,
        "proximity": None,
        "tau_pre_ok": True,
        "lux_ok": True,
        "proximity_ok": True,
        "conjunction": True,
        "reason": "gate_passed",
    }
    assert set(step) == {"fusion", "gate", "stage2", "budget", "alert"}
    assert step["alert"] is False
    assert step["fusion"].decision == EMERGENCY
    # No persistence-v1 keys leak into the legacy gate record.
    assert "raw_signal_gate" not in step["gate"]
    assert "triggered" not in step["stage2"]
    # Deterministic fixed fixture: a second session replays identically.
    again = FusionSession(LEGACY_CONFIG).decide(high_pair(0.0), 0.0)
    assert again["gate"] == step["gate"]
    assert again["stage2"] == step["stage2"]
    assert again["alert"] == step["alert"]
    assert again["fusion"].as_dict() == step["fusion"].as_dict()
