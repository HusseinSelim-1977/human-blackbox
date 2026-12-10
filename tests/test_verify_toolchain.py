"""Fail-closed toolchain preflight tests (tools/verify_toolchain.sh).

Each test builds a fake toolchain under tmp_path: shell-script java/gradle
executables, a fake Android SDK, and a fake repo root with a wrapper JAR.
The script is invoked with a hermetic environment (PATH contains only the fake
bin dir) so a real JDK 27 / Gradle on the host cannot leak in.
"""

import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "tools" / "verify_toolchain.sh"
BASH = shutil.which("bash")

MODULE_TASKS = (
    ":core:testDebugUnitTest",
    ":ml-fusion:testDebugUnitTest",
    ":app:testDebugUnitTest",
    ":data:testDebugUnitTest",
    ":testing:testDebugUnitTest",
)


def _executable(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _java(bindir: Path, major: int) -> Path:
    return _executable(
        bindir / "java",
        f'echo \'openjdk version "{major}.0.1" 2026-07-16\' >&2\nexit 0\n',
    )


def _gradle(bindir: Path, version: str = "8.7") -> Path:
    return _executable(
        bindir / "gradle",
        f"echo ''\necho 'Gradle {version}'\nexit 0\n",
    )


def _toolchain(tmp_path: Path, *, java_major: int = 21, gradle=True, jar=True):
    """Create fake repo + SDK + bin dir; return (env, repo, bindir)."""
    repo = tmp_path / "repo"
    (repo / "gradle" / "wrapper").mkdir(parents=True)
    if jar:
        (repo / "gradle" / "wrapper" / "gradle-wrapper.jar").write_bytes(b"PK-fake-jar")

    sdk = tmp_path / "sdk"
    (sdk / "platforms" / "android-34").mkdir(parents=True)

    bindir = tmp_path / "bin"
    bindir.mkdir()
    _java(bindir, java_major)
    if gradle:
        _gradle(bindir)

    env = {
        "PATH": str(bindir),
        "HOME": str(tmp_path),
        "ANDROID_HOME": str(sdk),
    }
    return env, repo, bindir


def _run(env, repo):
    return subprocess.run(
        [BASH, str(SCRIPT), str(repo)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_all_good_exits_zero_and_prints_module_commands(tmp_path):
    env, repo, _ = _toolchain(tmp_path)
    result = _run(env, repo)
    assert result.returncode == 0, result.stderr
    for task in MODULE_TASKS:
        assert task in result.stdout, f"{task} missing from:\n{result.stdout}"
    assert os.access(SCRIPT, os.X_OK), "tools/verify_toolchain.sh must be executable"


def test_java_27_is_rejected(tmp_path):
    env, repo, _ = _toolchain(tmp_path, java_major=27)
    result = _run(env, repo)
    assert result.returncode == 11, result.stderr
    assert "27" in result.stderr
    assert "AGP 8.5.2" in result.stderr
    assert "JDK 17" in result.stderr


def test_missing_gradle_is_rejected(tmp_path):
    env, repo, _ = _toolchain(tmp_path, gradle=False)
    result = _run(env, repo)
    assert result.returncode == 12, result.stderr
    assert "Gradle not found" in result.stderr


def test_missing_android_sdk_is_rejected(tmp_path):
    env, repo, _ = _toolchain(tmp_path)
    env.pop("ANDROID_HOME")
    result = _run(env, repo)
    assert result.returncode == 14, result.stderr
    assert "ANDROID_HOME" in result.stderr


def test_missing_wrapper_jar_is_rejected_with_regeneration_hint(tmp_path):
    env, repo, _ = _toolchain(tmp_path, jar=False)
    result = _run(env, repo)
    assert result.returncode == 15, result.stderr
    assert "gradle wrapper --gradle-version 8.7" in result.stderr
    assert not (repo / "gradle" / "wrapper" / "gradle-wrapper.jar").exists()
