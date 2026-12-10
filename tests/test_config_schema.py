"""P1.3: config/default.yaml schema guard.

Every top-level key must be listed here with a reason. The allowlist is the
contract: adding a key without wiring it to a reader is a schema change and
must be reviewed, not silently drifted in.

Removed in P1.3 (grep-proven unused before removal):
  - assumed_model_size, assumed_edge_compute, assumed_latency_ms,
    assumed_power_watts (no reader in modules/, tests/, scripts/)
  - sensor_types (only echoed by the demo script tests/test_config.py)
  - context_tags (no reader wired from config; ModalityScore.context_tags is a
    field, never populated from this block)
"""

from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "default.yaml"

ALLOWED_TOP_LEVEL = {
    "model_version",
    "emergency_thresholds",  # motion_detector, audio_detector, fusion.py
    "detectors",             # detector modules
    "fusion",                # fusion.py
    "inference_timeout_ms",  # documented runtime budget
    "batch_size",            # documented runtime budget
    "buffer_size",           # documented runtime budget
    "buffer",                # evidence buffer configuration
    "ambient_baselines",     # fusion.py ambient baselines
    "alert",                 # alert behaviour
}

REMOVED_KEYS = {
    "assumed_model_size",
    "assumed_edge_compute",
    "assumed_latency_ms",
    "assumed_power_watts",
    "sensor_types",
    "context_tags",
}


def _load():
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def test_config_loads_as_mapping():
    config = _load()
    assert isinstance(config, dict)
    assert config


def test_no_unknown_top_level_keys():
    unknown = set(_load()) - ALLOWED_TOP_LEVEL
    assert not unknown, f"unknown top-level config keys: {sorted(unknown)}"


def test_removed_keys_are_gone():
    present = set(_load()) & REMOVED_KEYS
    assert not present, f"keys scheduled for removal are still present: {sorted(present)}"


def test_required_sections_present():
    config = _load()
    for key in ("model_version", "detectors", "fusion", "alert"):
        assert key in config, f"required section missing: {key}"
    for modality in ("audio", "motion", "vision"):
        assert modality in config["detectors"]
