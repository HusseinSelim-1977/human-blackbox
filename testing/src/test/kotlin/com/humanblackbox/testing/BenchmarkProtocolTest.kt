package com.humanblackbox.testing

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Tests cover supplied vs TBD vs invalid behavior only; no performance values are asserted. */
class BenchmarkProtocolTest {
    private fun templateRecord(): MutableMap<String, Any?> = linkedMapOf(
        "schema_version" to BenchmarkProtocol.SCHEMA_VERSION,
        "record_id" to "TBD",
        "device_model" to "TBD",
        "os_version" to "TBD",
        "app_version" to "TBD",
        "model_ids" to linkedMapOf<String, Any?>(
            "audio" to "TBD",
            "motion" to "TBD",
            "vision" to "TBD",
            "fusion" to "TBD",
        ),
        "asset_ids" to linkedMapOf<String, Any?>(
            "model_bundle" to "TBD",
            "dataset_manifest" to "TBD",
            "class_map" to "TBD",
        ),
        "modality" to null,
        "sample_count" to null,
        "latency_ms" to linkedMapOf<String, Any?>(
            "mean_ms" to null,
            "p95_ms" to null,
            "max_ms" to null,
            "raw_samples_ms" to emptyList<Any?>(),
        ),
        "source_label" to "TBD",
        "captured_at" to "TBD",
    )

    private fun suppliedRecord(): Map<String, Any?> = linkedMapOf(
        "schema_version" to BenchmarkProtocol.SCHEMA_VERSION,
        "record_id" to "run-001",
        "device_model" to "Pixel 7 (operator device)",
        "os_version" to "Android 14, build UP1A.231005.007",
        "app_version" to "app-v2-dev-123",
        "model_ids" to linkedMapOf<String, Any?>(
            "audio" to "/sdcard/models/audio.tflite",
            "motion" to "TBD",
            "vision" to "TBD",
            "fusion" to "TBD",
        ),
        "asset_ids" to linkedMapOf<String, Any?>(
            "model_bundle" to "sha256:deadbeef",
            "dataset_manifest" to "manifest-v1.json",
            "class_map" to "class_map_v1.json",
        ),
        "modality" to "AUDIO",
        "sample_count" to 3,
        "latency_ms" to linkedMapOf<String, Any?>(
            "mean_ms" to 10.0,
            "p95_ms" to 12.0,
            "max_ms" to 13.0,
            "raw_samples_ms" to listOf(9.0, 10.0, 13.0),
        ),
        "source_label" to "operator-run on bench rig A",
        "captured_at" to "2026-11-29T12:00:00Z",
    )

    @Test
    fun missingRequiredFieldIsReported() {
        val record = templateRecord()
        record.remove("device_model")

        val validation = validateBenchmarkRecord(record)

        assertFalse(validation.readyForReview)
        assertTrue(validation.errors.any { "device_model" in it })
        assertEquals(FieldState.MISSING, validation.stateOf("device_model"))
    }

    @Test
    fun tbdTemplateIsStructurallyValidButUnmeasured() {
        val validation = validateBenchmarkRecord(templateRecord())

        assertFalse(validation.readyForReview)
        assertTrue(validation.errors.toString(), validation.errors.isEmpty())
        assertEquals(FieldState.TBD, validation.stateOf("device_model"))
        assertEquals(FieldState.TBD, validation.stateOf("sample_count"))
        assertEquals(FieldState.TBD, validation.stateOf("latency_ms.mean_ms"))
    }

    @Test
    fun fullySuppliedRecordIsReadyForReviewAndSeparatedFromTbd() {
        val validation = validateBenchmarkRecord(suppliedRecord())

        assertTrue(validation.errors.toString(), validation.errors.isEmpty())
        assertTrue(validation.readyForReview)
        assertEquals(FieldState.SUPPLIED, validation.stateOf("device_model"))
        assertEquals(FieldState.SUPPLIED, validation.stateOf("os_version"))
        assertEquals(FieldState.SUPPLIED, validation.stateOf("app_version"))
        assertEquals(FieldState.SUPPLIED, validation.stateOf("model_ids.audio"))
        assertEquals(FieldState.TBD, validation.stateOf("model_ids.motion"))
        assertEquals(FieldState.SUPPLIED, validation.stateOf("latency_ms.raw_samples_ms"))
    }

    @Test
    fun reportDistinguishesTbdFromSuppliedValues() {
        val report = formatBenchmarkReport(templateRecord())

        assertTrue(report.contains("TBD / UNMEASURED FIELDS"))
        assertTrue(report.contains("device_model: TBD / unmeasured"))
        assertTrue(report.contains("SUPPLIED FIELDS"))
        assertTrue(report.contains("schema_version: ${BenchmarkProtocol.SCHEMA_VERSION}"))
        assertTrue(report.contains("no device benchmark result claimed"))
    }

    @Test
    fun malformedProvenanceAndCountAreInvalid() {
        val record = templateRecord()
        record["captured_at"] = "not-a-timestamp"
        record["sample_count"] = -1

        val validation = validateBenchmarkRecord(record)

        assertFalse(validation.readyForReview)
        assertEquals(FieldState.INVALID, validation.stateOf("captured_at"))
        assertEquals(FieldState.INVALID, validation.stateOf("sample_count"))
    }
}
