"""Structural guards for Kotlin source contracts that broke CI compilation.

These catch the exact source-shape regressions seen in CI (missing imports,
wrong override signatures, missing constructor properties). They are not a
substitute for Gradle/Kotlin compilation, but they fail fast in the blocking
Python job.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_audio_capture_imports_await_close():
    text = _read("sensors/src/main/kotlin/com/humanblackbox/sensors/AudioCapture.kt")
    assert "import kotlinx.coroutines.channels.awaitClose" in text
    assert "awaitClose" in text


def test_sensing_service_onbind_matches_lifecycle_service_signature():
    text = _read("sensors/src/main/kotlin/com/humanblackbox/sensors/SensingService.kt")
    # LifecycleService.onBind takes non-null Intent; a nullable override does not compile.
    assert "override fun onBind(intent: Intent): IBinder?" in text
    assert "override fun onBind(intent: Intent?): IBinder?" not in text


def test_live_hardware_adapters_stores_context():
    text = _read("sensors/src/main/kotlin/com/humanblackbox/sensors/LiveHardwareAdapters.kt")
    assert "private val context: Context" in text


def test_modality_classifier_implementations_import_interface():
    cases = [
        "ml-audio/src/main/kotlin/com/humanblackbox/mlaudio/AudioClassifier.kt",
        "ml-motion/src/main/kotlin/com/humanblackbox/mlmotion/MotionClassifier.kt",
    ]
    for rel in cases:
        text = _read(rel)
        assert "import com.humanblackbox.core.ModalityClassifier" in text, rel
        assert ": ModalityClassifier" in text, rel
