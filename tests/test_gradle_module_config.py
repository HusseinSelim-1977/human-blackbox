"""Structural guards for Android module Gradle config.

Runs in the blocking Python job. Catches AGP 8 configuration failures that only
surface when Gradle evaluates Android modules (the Kotlin CI job is advisory).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _gradle_kts_files() -> list[Path]:
    return sorted(ROOT.glob("*/build.gradle.kts"))


def _has_build_config_field(text: str) -> bool:
    return bool(re.search(r"\bbuildConfigField\s*\(", text))


def _enables_build_config(text: str) -> bool:
    # AGP DSL: buildFeatures { buildConfig = true } (or buildConfig true).
    return bool(
        re.search(r"\bbuildConfig\s*=\s*true\b", text)
        or re.search(r"\bbuildConfig\s+true\b", text)
    )


def test_modules_using_buildconfigfield_enable_buildconfig():
    """AGP 8 disables BuildConfig by default; custom fields require opt-in."""
    offenders: list[str] = []
    for path in _gradle_kts_files():
        text = path.read_text(encoding="utf-8")
        if _has_build_config_field(text) and not _enables_build_config(text):
            offenders.append(path.relative_to(ROOT).as_posix())
    assert not offenders, (
        "BuildConfig fields declared but buildFeatures.buildConfig not enabled "
        "(AGP 8 default-off): " + ", ".join(offenders)
    )
