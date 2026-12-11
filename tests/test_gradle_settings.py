"""Structural guards for settings.gradle.kts repository configuration.

The Kotlin/Android CI job is advisory, so a settings script that does not
compile only shows up as a red non-evidential job. These tests run in the
blocking Python job.

The original CI failure was ``Unresolved reference: includeGroupBy``. That
method does not exist on Gradle 8.7's ``RepositoryContentDescriptor``; the
allowlist around it was also semantically wrong because it excluded
``androidx.*``, which every Android module in this repository depends on.
"""

from __future__ import annotations

import re
from pathlib import Path

SETTINGS_PATH = Path(__file__).resolve().parents[1] / "settings.gradle.kts"

# Methods on org.gradle.api.artifacts.repositories.RepositoryContentDescriptor
# in Gradle 8.7 (the version pinned by .github/workflows/ci.yml).
GRADLE_8_7_CONTENT_METHODS = frozenset(
    {
        "excludeGroup",
        "excludeGroupAndSubgroups",
        "excludeGroupByRegex",
        "excludeModule",
        "excludeModuleByRegex",
        "excludeVersion",
        "excludeVersionByRegex",
        "includeGroup",
        "includeGroupAndSubgroups",
        "includeGroupByRegex",
        "includeModule",
        "includeModuleByRegex",
        "includeVersion",
        "includeVersionByRegex",
        "notForConfigurations",
        "onlyForAttribute",
        "onlyForConfigurations",
    }
)


def _settings_text() -> str:
    return SETTINGS_PATH.read_text(encoding="utf-8")


def _matching_block(text: str, open_brace: int) -> str:
    """Return the text inside the braces starting at ``open_brace``."""
    depth = 1
    index = open_brace + 1
    while index < len(text) and depth:
        character = text[index]
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
        index += 1
    return text[open_brace + 1 : index - 1]


def _content_blocks(text: str) -> list[str]:
    """Return the body of every ``content { ... }`` block."""
    return [
        _matching_block(text, match.end() - 1)
        for match in re.finditer(r"\bcontent\s*\{", text)
    ]


def _google_content_blocks(text: str) -> list[str]:
    """Return content blocks nested inside ``google { ... }`` repository blocks."""
    blocks: list[str] = []
    for match in re.finditer(r"\bgoogle\s*\{", text):
        blocks.extend(_content_blocks(_matching_block(text, match.end() - 1)))
    return blocks


def test_settings_declares_standard_repositories_in_both_scopes():
    text = _settings_text()
    assert text.count("google()") == 2, "google() must be declared for plugins and dependencies"
    assert text.count("mavenCentral()") == 2
    assert text.count("gradlePluginPortal()") == 2


def test_include_group_by_is_not_a_gradle_api():
    """Regression guard for the exact CI failure."""
    assert not re.search(r"\bincludeGroupBy\s*\(", _settings_text()), (
        "includeGroupBy does not exist in Gradle 8.7; use includeGroup, "
        "includeGroupAndSubgroups, includeGroupByRegex or includeModule"
    )


def test_repository_content_filters_use_only_gradle_8_7_dsl():
    for block in _content_blocks(_settings_text()):
        calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", block))
        unknown = calls - GRADLE_8_7_CONTENT_METHODS
        assert not unknown, (
            f"settings.gradle.kts calls unknown repository content methods: {sorted(unknown)}"
        )


def test_google_repositories_have_no_content_allowlist():
    """The narrow allowlist broke Google-hosted dependency resolution.

    Keep google() unfiltered. If a filter is ever reintroduced, it must use
    group-level includes (checked above) and must not exclude androidx.* or the
    Firebase/Google groups this build resolves from Google Maven.
    """
    assert _google_content_blocks(_settings_text()) == [], (
        "google() must stay unfiltered; the removed allowlist omitted androidx.*, "
        "which only Google Maven hosts"
    )
