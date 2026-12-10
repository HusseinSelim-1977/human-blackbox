"""Guard the claims ledger against accidental promotion of unrun/unmeasured work.

This test is intentionally narrow: it keeps operator-runbook claims honest by
asserting that rows which require a real toolchain or device remain
UNMEASURED/UNVERIFIED until evidence exists.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLAIMS = ROOT / "docs" / "CLAIMS_EVIDENCE.md"
TOOLCHAIN_RUNBOOK = ROOT / "docs" / "TOOLCHAIN_RUNBOOK.md"
DEVICE_RUNBOOK = ROOT / "docs" / "DEVICE_MEASUREMENT_RUNBOOK.md"

# Rows that must not be promoted without a real run / real hardware export.
GUARDED_ROWS = ("C6", "C9", "C10", "C11", "C12")
ALLOWED_STATUSES = {"UNMEASURED", "UNVERIFIED"}


def _parse_claim_rows(text: str) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    headers: list[str] | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not cells:
            continue
        if headers is None:
            headers = [cell.upper() for cell in cells]
            continue
        # Skip separator row like | --- | --- |
        if all(set(cell) <= {"-", ":"} and cell for cell in cells):
            continue
        if headers and len(cells) != len(headers):
            # Tolerate minor formatting drift by padding/trimming.
            if len(cells) < len(headers):
                cells = cells + [""] * (len(headers) - len(cells))
            else:
                cells = cells[: len(headers)]
        row = dict(zip(headers, cells))
        claim_id = row.get("ID", "").strip()
        if claim_id:
            rows[claim_id] = row
    return rows


def _status_value(row: dict[str, str]) -> str:
    # Status cell may contain extra qualifiers; normalize to the leading token.
    status = row.get("STATUS", "").strip().upper()
    # Collapse internal whitespace.
    return " ".join(status.split())


def test_claims_ledger_exists_and_parses():
    assert CLAIMS.is_file(), f"missing ledger: {CLAIMS}"
    rows = _parse_claim_rows(CLAIMS.read_text(encoding="utf-8"))
    assert rows, "no claim rows parsed from docs/CLAIMS_EVIDENCE.md"
    for claim_id in GUARDED_ROWS:
        assert claim_id in rows, f"ledger missing guarded row {claim_id}"


def test_guarded_rows_are_not_verified():
    rows = _parse_claim_rows(CLAIMS.read_text(encoding="utf-8"))
    for claim_id in GUARDED_ROWS:
        status = _status_value(rows[claim_id])
        # Must not be promoted to VERIFIED (but "UNVERIFIED" contains "VERIFIED",
        # so check allowed set / explicit prefix rather than substring).
        is_allowed = any(
            status == allowed or status.startswith(allowed + " ") or status.startswith(allowed + "(")
            for allowed in ALLOWED_STATUSES
        )
        assert is_allowed, (
            f"{claim_id} must be UNMEASURED or UNVERIFIED until real evidence exists; "
            f"found status {rows[claim_id].get('STATUS', '')!r}"
        )
        assert not (status == "VERIFIED" or status.startswith("VERIFIED ")), (
            f"{claim_id} was promoted to VERIFIED without this test being updated: "
            f"{rows[claim_id].get('STATUS', '')!r}"
        )


def test_runbooks_exist():
    assert TOOLCHAIN_RUNBOOK.is_file(), f"missing runbook: {TOOLCHAIN_RUNBOOK}"
    assert DEVICE_RUNBOOK.is_file(), f"missing runbook: {DEVICE_RUNBOOK}"


def test_toolchain_runbook_contains_required_commands_and_modules():
    text = TOOLCHAIN_RUNBOOK.read_text(encoding="utf-8")
    required = [
        "bash tools/check_v2_build.sh",
        "gradle wrapper --gradle-version 8.7",
        ":core:testDebugUnitTest",
        ":ml-fusion:testDebugUnitTest",
        ":app:testDebugUnitTest",
        ":data:testDebugUnitTest",
        "Temurin",
        "17",
        "Gradle 8.7",
        "34.0.0",
        "android-34",
        "test-results/testDebugUnitTest",
        "AlertFallbackTest",
        "KeyCustodyTest",
        "C9",
        "C10",
        "C11",
        "UNVERIFIED",
        "advisory",
        "continue-on-error",
    ]
    lower = text.lower()
    for needle in required:
        assert needle.lower() in lower, f"TOOLCHAIN_RUNBOOK.md missing required token: {needle!r}"


def test_device_runbook_contains_required_commands_and_provenance():
    text = DEVICE_RUNBOOK.read_text(encoding="utf-8")
    required = [
        "DeviceProfileTest",
        "device_profile.py",
        "Perfetto",
        "dumpsys meminfo",
        "batterystats",
        "thermalservice",
        "--latency-csv",
        "--meminfo",
        "--batterystats",
        "--thermal",
        "device_profile_summary.json",
        "device_profile_summary.md",
        "commit SHA",
        "device model",
        "OS",
        "build",
        "tool version",
        "date",
        "C12",
        "UNMEASURED",
        "connectedDebugAndroidTest",
    ]
    lower = text.lower()
    for needle in required:
        assert needle.lower() in lower, f"DEVICE_MEASUREMENT_RUNBOOK.md missing required token: {needle!r}"
