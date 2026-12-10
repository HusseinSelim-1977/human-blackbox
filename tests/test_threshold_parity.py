"""D6: config/default.yaml must match the running Python fusion defaults.

The YAML is the operator-facing configuration; `modules/fusion.py` holds the
defaults used when a caller passes an empty config (as the alert-ladder tests
and the Android-side golden fixtures do). They drifted once (0.55 vs 0.65), so
this test pins them together.
"""

from pathlib import Path

import yaml

from modules.fusion import DEFAULT_THRESHOLD, DEFAULT_WEIGHTS

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "default.yaml"


def _fusion_config() -> dict:
    with CONFIG_PATH.open() as handle:
        return yaml.safe_load(handle)["fusion"]


def test_yaml_threshold_matches_python_default() -> None:
    config = _fusion_config()
    assert config["threshold"] == DEFAULT_THRESHOLD


def test_yaml_weights_match_python_defaults() -> None:
    config = _fusion_config()
    weights = config["weights"]
    assert set(weights) == set(DEFAULT_WEIGHTS)
    for modality, expected in DEFAULT_WEIGHTS.items():
        assert weights[modality] == expected, modality


def test_yaml_weights_are_normalised() -> None:
    weights = _fusion_config()["weights"]
    assert abs(sum(weights.values()) - 1.0) < 1e-9
