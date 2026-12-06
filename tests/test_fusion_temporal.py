"""Synthetic test for fusion temporal coherence with updated config."""

import pytest

from modules.fusion import FusionSession, FusionStrategy, TemporalGate
from modules.types import ModalityScore, EMERGENCY, NORMAL


def test_motion_leads_audio():
    """Test motion precedes audio within temporal window."""
    config = {
        "weights": {"AUDIO": 0.40, "MOTION": 0.35, "VISION": 0.25},
        "threshold": 0.55,
        "min_confidence": 0.30,
        "require_two_modalities": True,
        "temporal_window": 0.35,
        "temporal_precedence": 0.18,
        "event_duration_window": 0.35,
    }

    # Motion spike at t=0.0, audio spike at t=0.15 (within 0.35s window)
    motion_score = ModalityScore(
        score=0.75,
        confidence=0.85,
        decision=EMERGENCY,
        timestamp=0.0,
        modality_type="motion",
        raw_features={"accel_magnitude": 0.8},
    )
    audio_score = ModalityScore(
        score=0.70,
        confidence=0.80,
        decision=EMERGENCY,
        timestamp=0.15,
        modality_type="audio",
        raw_features={"energy": 0.75},
    )

    fusion = FusionStrategy(config)
    result = fusion.decide([motion_score, audio_score], config)

    assert result.decision == EMERGENCY, f"Expected EMERGENCY, got {result.decision}"
    assert result.raw_features["temporal_coherence"] > 0.5, \
        f"Temporal coherence too low: {result.raw_features['temporal_coherence']}"
    assert result.raw_features["duration_span"] > 0.0, \
        f"Duration span too low: {result.raw_features['duration_span']}"

    print(f"✓ Motion→Audio temporal coherence test passed")
    print(f"  Score: {result.score:.3f}, Confidence: {result.confidence:.3f}")
    print(f"  Temporal Coherence: {result.raw_features['temporal_coherence']:.3f}")
    print(f"  Event Duration Span: {result.raw_features['duration_span']:.3f}s")


def test_audio_standalone_never_alerts():
    """Single-modality evidence can never stage an alert, even at high score."""
    config = {
        "weights": {"AUDIO": 0.40, "MOTION": 0.35, "VISION": 0.25},
        "threshold": 0.55,
        "min_confidence": 0.30,
        "require_two_modalities": False,
        "temporal_window": 0.35,
        "temporal_precedence": 0.18,
        "event_duration_window": 0.35,
    }

    audio_score = ModalityScore(
        score=0.65,
        confidence=0.75,
        decision=EMERGENCY,
        timestamp=1.5,
        modality_type="audio",
        raw_features={"energy": 0.65},
    )

    fusion = FusionStrategy(config)
    result = fusion.decide([audio_score], config)

    assert result.decision == NORMAL, f"Expected NORMAL, got {result.decision}"
    print(f"✓ Single modality is rejected by the hard safety floor")
    print(f"  Score: {result.score:.3f}, Confidence: {result.confidence:.3f}")


def test_long_duration_capture():
    """Test that longer event_duration_window captures extended events."""
    config = {
        "weights": {"AUDIO": 0.40, "MOTION": 0.35, "VISION": 0.25},
        "threshold": 0.55,
        "min_confidence": 0.30,
        "require_two_modalities": True,
        "temporal_window": 0.35,
        "temporal_precedence": 0.18,
        "event_duration_window": 0.35,
    }

    # Motion at t=0.0, audio at t=0.30 (near the edge of 0.35s window)
    motion_score = ModalityScore(
        score=0.70,
        confidence=0.78,
        decision=EMERGENCY,
        timestamp=0.0,
        modality_type="motion",
        raw_features={"accel_magnitude": 0.72},
    )
    audio_score = ModalityScore(
        score=0.68,
        confidence=0.76,
        decision=EMERGENCY,
        timestamp=0.30,
        modality_type="audio",
        raw_features={"energy": 0.70},
    )

    fusion = FusionStrategy(config)
    result = fusion.decide([motion_score, audio_score], config)

    assert result.decision == EMERGENCY, f"Expected EMERGENCY, got {result.decision}"
    print(f"✓ Long duration capture test passed")
    print(f"  Score: {result.score:.3f}, Confidence: {result.confidence:.3f}")
    print(f"  Event Duration Span: {result.raw_features['duration_span']:.3f}s")


PERSISTENCE_CONFIG = {
    "fusion": {
        "weights": {"AUDIO": 0.5, "MOTION": 0.5, "VISION": 0.0},
        "threshold": 0.70,
        "min_confidence": 0.30,
        "require_two_modalities": True,
        "temporal": {"ema_alpha": 1.0, "confirmation_ms": 1500, "max_gap_ms": 500},
        "stage2": {
            "tau_pre_min": 0.0,
            "lux_min": 0.0,
            "proximity_required": False,
        },
    }
}


def high_pair(timestamp):
    return [
        ModalityScore(0.90, 0.90, EMERGENCY, timestamp, "AUDIO", {"source": "test"}),
        ModalityScore(0.90, 0.90, EMERGENCY, timestamp, "MOTION", {"source": "test"}),
    ]


def feed(session, times, scores=None):
    return [session.decide(scores or high_pair(t), t * 1000) for t in times]


def test_1_4_seconds_does_not_alert_but_1_6_seconds_does():
    session = FusionSession(PERSISTENCE_CONFIG)
    short = feed(session, [0.0, 0.5, 1.0, 1.4])
    assert all(not step["alert"] for step in short)
    assert short[-1]["gate"]["streak_ms"] == pytest.approx(1400)
    assert short[-1]["gate"]["gate_reason"] == "pending_persistence"

    session2 = FusionSession(PERSISTENCE_CONFIG)
    long = feed(session2, [0.0, 0.5, 1.0, 1.5, 1.6])
    assert long[-1]["alert"] is True
    assert long[-1]["gate"]["streak_ms"] == pytest.approx(1600)
    assert long[-1]["gate"]["gate_reason"] == "confirmed"


def test_timestamp_gap_and_subthreshold_sample_reset_streak():
    session = FusionSession(PERSISTENCE_CONFIG)
    feed(session, [0.0, 0.5, 1.0])
    after_gap = session.decide(high_pair(1.8), 1.8 * 1000)
    assert after_gap["gate"]["streak_ms"] == pytest.approx(0.0)
    assert after_gap["alert"] is False

    session2 = FusionSession(PERSISTENCE_CONFIG)
    feed(session2, [0.0, 0.5, 1.0])
    gap_scores = [
        ModalityScore(0.50, 0.90, NORMAL, 1.5 * 1000, "AUDIO", {}),
        ModalityScore(0.50, 0.90, NORMAL, 1.5 * 1000, "MOTION", {}),
    ]
    subthreshold = session2.decide(gap_scores, 1.5 * 1000)
    assert subthreshold["gate"]["gate_reason"] == "below_threshold"
    assert subthreshold["gate"]["streak_ms"] == 0.0
    final = feed(session2, [2.0, 2.5, 3.0, 3.6] * 1000)[-1]
    assert final["alert"] is True


def test_single_modality_never_passes_temporal_gate():
    session = FusionSession(PERSISTENCE_CONFIG)
    single = [
        ModalityScore(0.99, 0.99, EMERGENCY, t, "AUDIO", {"source": "test"})
        for t in [0.0, 0.5, 1.0, 1.5, 2.0]
    ]
    results = [session.decide([score], t) for t, score in zip([0.0, 0.5, 1.0, 1.5, 2.0], single)]
    assert all(not step["alert"] for step in results)
    assert results[-1]["gate"]["gate_reason"] == "single_modality_never_alerts"


def test_ema_alpha_must_be_in_unit_interval():
    cfg = {
        "fusion": {
            **PERSISTENCE_CONFIG["fusion"],
            "temporal": {"ema_alpha": 0.0, "confirmation_ms": 1500},
        }
    }
    with pytest.raises(ValueError):
        TemporalGate(cfg)


def test_budget_overrun_does_not_drop_temporal_alerts():
    cfg = {
        "fusion": {
            **PERSISTENCE_CONFIG["fusion"],
            "budget": {"stage1_budget_ms": 1.0},
        }
    }
    session = FusionSession(cfg)
    results = [session.decide(high_pair(t), t * 1000, stage1_latency_ms=20.0)
               for t in [0.0, 0.5, 1.0, 1.5, 1.6]]
    assert results[-1]["alert"] is True
    assert results[-1]["budget"]["dropped_windows"] == 5
    assert session.budget.replay()[-1]["alerts_preserved"] is True


if __name__ == "__main__":
    test_motion_leads_audio()
    print()
    test_audio_standalone()
    print()
    test_long_duration_capture()
