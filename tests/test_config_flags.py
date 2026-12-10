"""The ``temporal_persistence_v1`` rollout flag is discoverable and default-OFF.

``config/default.yaml`` ships the nested spelling the resolver already accepts.
With that value present and false, fusion must resolve the flag to OFF and
reproduce the legacy (pre-persistence) output exactly for a fixed fixture. The
code-only dotted aliases must stay consistent with the nested spelling so both
remain interchangeable.
"""

import copy
from pathlib import Path

import pytest
import yaml

from modules.fusion import FusionSession, TemporalGate
from modules.modality_types import AUDIO, EMERGENCY, MOTION, ModalityScore

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "default.yaml"


def load_config():
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def high_pair(timestamp, score=0.90):
    """Fixed two-modality fixture, same shape as test_fusion_persistence."""
    return [
        ModalityScore(score, score, EMERGENCY, timestamp, AUDIO, {"source": "test"}),
        ModalityScore(score, score, EMERGENCY, timestamp, MOTION, {"source": "test"}),
    ]


def test_yaml_flag_is_present_nested_and_off():
    config = load_config()
    temporal = config["fusion"]["temporal"]
    assert "persistence_v1" in temporal
    assert temporal["persistence_v1"] is False
    # The flag is nested, not a top-level schema key.
    assert "temporal_persistence_v1" not in config


def test_repo_config_resolves_flag_off():
    config = load_config()
    assert TemporalGate(config).persistence_enabled is False


def test_repo_config_produces_legacy_output_exactly():
    config = load_config()
    step = FusionSession(config).decide(high_pair(0.0), 0.0)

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
        "tau_pre": pytest.approx(0.18),
        "lux": None,
        "proximity": None,
        "tau_pre_ok": True,
        "lux_ok": False,
        "proximity_ok": False,
        "conjunction": False,
        "reason": "gate_failed:lux,proximity",
    }
    assert set(step) == {"fusion", "gate", "stage2", "budget", "alert"}
    assert step["alert"] is False
    assert step["fusion"].decision == EMERGENCY
    # No persistence-v1 keys leak into the legacy records.
    assert "raw_signal_gate" not in step["gate"]
    assert "triggered" not in step["stage2"]

    # Removing the false flag changes nothing: legacy path is the default.
    without_flag = copy.deepcopy(config)
    del without_flag["fusion"]["temporal"]["persistence_v1"]
    legacy = FusionSession(without_flag).decide(high_pair(0.0), 0.0)
    assert legacy["gate"] == step["gate"]
    assert legacy["stage2"] == step["stage2"]
    assert legacy["alert"] == step["alert"]
    assert legacy["fusion"].as_dict() == step["fusion"].as_dict()


def test_code_only_dotted_aliases_still_resolve_and_match_nested():
    enabled = load_config()
    enabled["fusion"]["temporal"]["persistence_v1"] = True
    nested_step = FusionSession(enabled).decide(high_pair(0.0), 0.0)
    assert nested_step["gate"]["raw_signal_gate"] is True
    assert nested_step["stage2"]["persistence_ok"] is False
    assert nested_step["stage2"]["trigger_state"] == "stage2_blocked"

    dotted = load_config()
    del dotted["fusion"]["temporal"]["persistence_v1"]
    dotted["fusion"]["temporal_persistence_v1"] = True
    assert TemporalGate(dotted).persistence_enabled is True
    dotted_step = FusionSession(dotted).decide(high_pair(0.0), 0.0)
    assert dotted_step["gate"] == nested_step["gate"]
    assert dotted_step["stage2"]["trigger_state"] == "stage2_blocked"

    top_level = load_config()
    del top_level["fusion"]["temporal"]["persistence_v1"]
    top_level["temporal_persistence_v1"] = True
    assert TemporalGate(top_level).persistence_enabled is True
    top_step = FusionSession(top_level).decide(high_pair(0.0), 0.0)
    assert top_step["gate"] == nested_step["gate"]
    assert top_step["stage2"]["trigger_state"] == "stage2_blocked"
