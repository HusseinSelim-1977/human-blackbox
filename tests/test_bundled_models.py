"""Guards for bundling operator-supplied TFLite assets into the APK.

The repository ships only operator-supplied binaries whose hashes are recorded
in ``docs/model_sourcing/PROGRESS.md``. These tests keep three things true: the
asset directory the runtime reads exists, the Gradle fail-closed gate stays
opt-in and wired to the offline checker, and the checker's expected paths match
the Kotlin runtime paths. They never fabricate an asset.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = ROOT / "app" / "src" / "main" / "assets" / "models"
GRADLE = ROOT / "app" / "build.gradle.kts"
LOADER = ROOT / "localruntime" / "src" / "main" / "kotlin" / "com" / "humanblackbox" / "localruntime" / "LocalModelLoader.kt"
CHECKER = ROOT / "scripts" / "python" / "check_local_models.py"
DOC = ROOT / "docs" / "BUNDLED_MODELS.md"
sys.path.insert(0, str(ROOT / "scripts" / "python"))

import check_local_models as checker  # noqa: E402


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), "--asset-base", str(ASSET_DIR), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_bundled_asset_directory_exists():
    assert ASSET_DIR.is_dir(), f"missing asset directory: {ASSET_DIR}"


def test_runtime_and_checker_expect_the_same_paths():
    kotlin_paths = set(re.findall(r'"(models/[A-Za-z0-9_]+\.tflite)"', LOADER.read_text(encoding="utf-8")))
    assert kotlin_paths, "no models/*.tflite paths found in LocalModelLoader.kt"
    assert kotlin_paths == set(checker.EXPECTED_ASSETS)


def test_only_expected_binaries_are_committed():
    committed = {p.name for p in ASSET_DIR.iterdir() if p.name != ".gitkeep"}
    expected = {Path(relative).name for relative in checker.EXPECTED_ASSETS}
    assert committed <= expected, (
        "unexpected model binaries in the assets directory; every asset must be "
        f"operator-supplied and named in EXPECTED_ASSETS; found {sorted(committed - expected)}"
    )


def test_committed_binaries_are_tflite_and_documented():
    """A committed binary must be a real TFLite file with a recorded sha256."""
    progress = (ROOT / "docs" / "model_sourcing" / "PROGRESS.md").read_text(encoding="utf-8")
    committed = sorted(p for p in ASSET_DIR.iterdir() if p.name != ".gitkeep")
    assert committed, "no bundled model binaries found; the installed artifacts were removed"
    for path in committed:
        payload = path.read_bytes()
        assert payload[4:8] == b"TFL3", f"{path.name} is not a TFLite flatbuffer"
        digest = hashlib.sha256(payload).hexdigest()
        assert digest in progress, (
            f"{path.name} sha256 {digest} is not documented in "
            "docs/model_sourcing/PROGRESS.md; record provenance before committing"
        )


def test_gradle_gate_is_opt_in_and_fail_closed():
    text = GRADLE.read_text(encoding="utf-8")
    for token in (
        "requireBundledModels",
        "check_local_models.py",
        "--require-all",
        "app/src/main/assets",
        "preBuild",
    ):
        assert token in text, f"app/build.gradle.kts missing bundling token: {token!r}"
    assert "assembleDebug -PrequireBundledModels=true" in DOC.read_text(encoding="utf-8")


def test_checker_is_informational_by_default():
    result = _run()
    assert result.returncode == 0, result.stderr
    assert "existence" in DOC.read_text(encoding="utf-8")


def test_require_all_exit_matches_actual_presence():
    present = [path for path in checker.EXPECTED_ASSETS if (ASSET_DIR / path).is_file()]
    result = _run("--require-all")
    expected = 0 if len(present) == len(checker.EXPECTED_ASSETS) else 1
    assert result.returncode == expected, result.stdout + result.stderr
