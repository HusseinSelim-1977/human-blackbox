"""P1.0: legacy fusion outputs must not drift silently.

The fixture is produced by `scripts/python/generate_golden_fixtures.py` running
the real code, so this test can only fail when behaviour actually changed.
Comparison is exact on the documented fields; floats round-trip exactly through
JSON.

An intentional behaviour change (for example the D2 hysteresis fix on the Kotlin
side, or a future evaluated threshold change) must update the fixture in the same
task and be listed in docs/PROGRESS.md. Updating the fixture without such a note
is a review failure, not a green test.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.golden_scenarios import SCENARIOS, run_scenario

FIXTURE = Path(__file__).parent / "fixtures" / "golden" / "legacy_fusion.json"


@pytest.fixture(scope="module")
def golden() -> dict:
    assert FIXTURE.exists(), (
        "missing golden fixture; run python3 scripts/python/generate_golden_fixtures.py"
    )
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_covers_every_scenario(golden: dict) -> None:
    assert set(golden["scenarios"]) == set(SCENARIOS)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenario_matches_fixture(name: str, golden: dict) -> None:
    current = run_scenario(name)
    expected = golden["scenarios"][name]
    assert len(current) == len(expected), f"{name}: step count changed"
    for index, (got, want) in enumerate(zip(current, expected)):
        assert got == want, (
            f"{name} step {index} drifted from the recorded behaviour: {got} != {want}"
        )
