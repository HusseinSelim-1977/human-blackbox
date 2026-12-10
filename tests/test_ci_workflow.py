"""Structural guards for .github/workflows/ci.yml.

The Kotlin/Android job is advisory: it is allowed to fail and its result must never
be presented as evidence. These tests assert the workflow structure that keeps the
Python gate blocking and keeps the Kotlin job reproducible and honestly labelled.
They are structural, not order-dependent.
"""

from pathlib import Path

import yaml

WORKFLOW_PATH = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def _load():
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    return yaml.safe_load(text), text


def _job(workflow, name):
    jobs = workflow["jobs"]
    assert name in jobs, f"job {name!r} missing; found {sorted(jobs)}"
    return jobs[name]


def _steps(job):
    return job.get("steps") or []


def _step_using(job, needle):
    return [s for s in _steps(job) if needle in str(s.get("uses", ""))]


def _run_commands(job):
    return "\n".join(str(s.get("run", "")) for s in _steps(job))


def test_workflow_parses():
    workflow, _ = _load()
    assert isinstance(workflow, dict)
    assert workflow["jobs"]


def test_python_job_is_blocking():
    workflow, _ = _load()
    python = _job(workflow, "python")
    assert python.get("continue-on-error") in (None, False)
    for step in _steps(python):
        assert step.get("continue-on-error") not in (True, "true"), (
            "the Python job must stay blocking; a step sets continue-on-error"
        )
    # The blocking gate must still run the suite and the repo validator.
    commands = _run_commands(python)
    assert "pytest" in commands
    assert "validate_repo.py" in commands


def test_python_job_installs_numpy_dependency():
    """Test modules import numpy at collection time; CI must install it."""
    workflow, _ = _load()
    python = _job(workflow, "python")
    commands = _run_commands(python)
    assert "numpy" in commands, (
        "the blocking Python job does not install numpy, so tests/test_audio_detector.py "
        "and tests/test_vision_detector.py fail during collection"
    )


def test_kotlin_job_is_advisory():
    workflow, _ = _load()
    kotlin = _job(workflow, "kotlin")
    assert kotlin.get("continue-on-error") is True


def test_kotlin_job_uses_jdk_17():
    workflow, _ = _load()
    kotlin = _job(workflow, "kotlin")
    java_steps = _step_using(kotlin, "actions/setup-java")
    assert java_steps, "no actions/setup-java step in the kotlin job"
    with_block = java_steps[0].get("with") or {}
    assert str(with_block.get("java-version")) == "17"
    assert str(with_block.get("distribution")).lower() == "temurin"


def test_kotlin_job_pins_gradle_8_7():
    workflow, _ = _load()
    kotlin = _job(workflow, "kotlin")
    gradle_steps = _step_using(kotlin, "gradle/actions/setup-gradle")
    assert gradle_steps, "no gradle/actions/setup-gradle step in the kotlin job"
    with_block = gradle_steps[0].get("with") or {}
    assert str(with_block.get("gradle-version")) == "8.7"


def test_kotlin_job_installs_android_sdk_34():
    workflow, _ = _load()
    kotlin = _job(workflow, "kotlin")
    assert _step_using(kotlin, "android-actions/setup-android"), (
        "no android-actions/setup-android step in the kotlin job"
    )
    commands = _run_commands(kotlin)
    assert "platforms;android-34" in commands
    assert "build-tools;34.0.0" in commands


def test_kotlin_job_does_not_request_removed_tools_package():
    """setup-android's default "tools platform-tools" fails on current SDK repos."""
    workflow, _ = _load()
    kotlin = _job(workflow, "kotlin")
    setup = _step_using(kotlin, "android-actions/setup-android")[0]
    packages = str((setup.get("with") or {}).get("packages", "")).split()
    assert packages, (
        "set packages explicitly; the action default requests the removed 'tools' package"
    )
    assert "tools" not in packages, (
        "the legacy 'tools' SDK package was removed; sdkmanager exits 1 when it is requested"
    )
    assert "platform-tools" in packages


def test_kotlin_job_runs_all_named_module_unit_tests():
    workflow, _ = _load()
    kotlin = _job(workflow, "kotlin")
    commands = _run_commands(kotlin)
    for module in ("core", "ml-fusion", "app", "data", "testing"):
        assert f":{module}:testDebugUnitTest" in commands, (
            f"kotlin job does not run :{module}:testDebugUnitTest"
        )


def test_kotlin_job_uploads_artifacts_always():
    workflow, _ = _load()
    kotlin = _job(workflow, "kotlin")
    uploads = _step_using(kotlin, "actions/upload-artifact")
    assert uploads, "no actions/upload-artifact step in the kotlin job"
    upload = uploads[0]
    assert "v4" in str(upload["uses"])
    if_condition = str(upload.get("if", "")).replace(" ", "").lower()
    assert "always()" in if_condition, "artifact upload must run even when tests fail"
    with_block = upload.get("with") or {}
    artifact_name = str(with_block.get("name", ""))
    assert artifact_name, "artifact upload has no name"
    assert "run_id" in artifact_name or "run_number" in artifact_name, (
        "artifact name should be unique per run"
    )
    paths = str(with_block.get("path", ""))
    assert "test-results" in paths, "JUnit XML results are not uploaded"
    assert ".log" in paths or "reports" in paths, "build logs are not uploaded"


def test_kotlin_job_states_its_result_is_advisory():
    workflow, text = _load()
    kotlin = _job(workflow, "kotlin")
    haystack = " ".join(
        [
            str(kotlin.get("name", "")),
            text,
            " ".join(str(s.get("name", "")) for s in _steps(kotlin)),
        ]
    ).lower()
    assert "advisory" in haystack
    assert "non-evidential" in haystack or "not evidence" in haystack


def test_workflow_references_no_secrets():
    _, text = _load()
    assert "${{ secrets." not in text
