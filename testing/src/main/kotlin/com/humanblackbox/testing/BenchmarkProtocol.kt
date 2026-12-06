package com.humanblackbox.testing

import java.time.Instant
import java.time.OffsetDateTime
import java.util.Locale

/**
 * Validation and reporting for operator-supplied device benchmark records.
 *
 * This object is pure: it reads an already-parsed JSON object (as a map) and
 * formats text. It never runs a device, a model, an app or a benchmark, never
 * fetches data, and never derives or invents a performance number. "TBD",
 * null and empty arrays are unmeasured states, not results.
 *
 * See benchmark.schema.json, benchmark.template.json and README.md in this
 * module for the operator procedure.
 */
object BenchmarkProtocol {
    const val SCHEMA_VERSION: String = "1.0.0"
    const val TBD: String = "TBD"
    const val SCHEMA_ASSET: String = "benchmark.schema.json"
    const val TEMPLATE_ASSET: String = "benchmark.template.json"
    const val RAW_SAMPLES_FIELD: String = "raw_samples_ms"

    val REQUIRED_FIELDS: List<String> = listOf(
        "schema_version",
        "record_id",
        "device_model",
        "os_version",
        "app_version",
        "model_ids",
        "asset_ids",
        "modality",
        "sample_count",
        "latency_ms",
        "source_label",
        "captured_at",
    )
    val MODEL_ID_FIELDS: List<String> = listOf("audio", "motion", "vision", "fusion")
    val ASSET_ID_FIELDS: List<String> = listOf("model_bundle", "dataset_manifest", "class_map")
    val LATENCY_FIELDS: List<String> = listOf("mean_ms", "p95_ms", "max_ms")
    val MODALITIES: Set<String> = setOf("AUDIO", "MOTION", "VISION", "FUSION")
}

enum class FieldState { SUPPLIED, TBD, MISSING, INVALID }

data class FieldStatus(
    val field: String,
    val state: FieldState,
    /** Display text for a supplied field; null for other states. */
    val value: String? = null,
)

data class BenchmarkValidation(
    val fields: List<FieldStatus>,
    val errors: List<String>,
) {
    /** True only when every required field is supplied and no rule was violated. */
    val readyForReview: Boolean
        get() = errors.isEmpty() && fields.isNotEmpty() && fields.all { it.state == FieldState.SUPPLIED }

    fun stateOf(field: String): FieldState =
        fields.firstOrNull { it.field == field }?.state ?: FieldState.MISSING
}

/** Validate a parsed benchmark record against the fields in benchmark.schema.json. */
fun validateBenchmarkRecord(record: Map<*, *>): BenchmarkValidation {
    val statuses = mutableListOf<FieldStatus>()
    val errors = mutableListOf<String>()

    fun missing(field: String) {
        errors += "Missing required field: $field"
        statuses += FieldStatus(field, FieldState.MISSING)
    }

    fun placeholder(field: String) {
        statuses += FieldStatus(field, FieldState.TBD)
    }

    fun invalid(field: String, reason: String) {
        errors += "$field: $reason"
        statuses += FieldStatus(field, FieldState.INVALID, reason)
    }

    fun supplied(field: String, value: String) {
        statuses += FieldStatus(field, FieldState.SUPPLIED, value)
    }

    fun stringField(field: String, check: (String) -> String? = { null }) {
        // Absence is already reported by the REQUIRED_FIELDS pass above.
        if (!record.containsKey(field)) return
        when (val value = record[field]) {
            null, BenchmarkProtocol.TBD -> placeholder(field)
            is String -> {
                if (value.isBlank()) {
                    placeholder(field)
                    return
                }
                val problem = check(value)
                if (problem == null) supplied(field, value) else invalid(field, problem)
            }
            else -> invalid(field, "expected a string, \"TBD\" or null")
        }
    }

    BenchmarkProtocol.REQUIRED_FIELDS.forEach { field ->
        if (!record.containsKey(field)) missing(field)
    }

    if (record.containsKey("schema_version")) {
        val version = record["schema_version"]
        if (version == BenchmarkProtocol.SCHEMA_VERSION) {
            supplied("schema_version", BenchmarkProtocol.SCHEMA_VERSION)
        } else {
            invalid("schema_version", "expected \"${BenchmarkProtocol.SCHEMA_VERSION}\"")
        }
    }

    listOf("record_id", "device_model", "os_version", "app_version", "source_label")
        .forEach { field -> stringField(field) }
    stringField("captured_at") { value ->
        if (isIsoTimestamp(value)) null
        else "expected an ISO-8601 date-time with an explicit offset or Z, \"TBD\" or null"
    }

    if (record.containsKey("modality")) {
        when (val value = record["modality"]) {
            null, BenchmarkProtocol.TBD -> placeholder("modality")
            is String -> {
                if (value in BenchmarkProtocol.MODALITIES) {
                    supplied("modality", value)
                } else {
                    invalid("modality", "expected one of ${BenchmarkProtocol.MODALITIES.sorted().joinToString()}")
                }
            }
            else -> invalid("modality", "expected a modality string, \"TBD\" or null")
        }
    }

    fun idObject(field: String, children: List<String>) {
        if (!record.containsKey(field)) return
        val nested = record[field]
        if (nested !is Map<*, *>) {
            invalid(field, "expected an object")
            return
        }
        children.forEach { child ->
            val path = "$field.$child"
            if (!nested.containsKey(child)) {
                missing(path)
                return@forEach
            }
            when (val value = nested[child]) {
                null, BenchmarkProtocol.TBD -> placeholder(path)
                is String -> {
                    if (value.isBlank()) placeholder(path) else supplied(path, value)
                }
                else -> invalid(path, "expected a string, \"TBD\" or null")
            }
        }
    }

    idObject("model_ids", BenchmarkProtocol.MODEL_ID_FIELDS)
    idObject("asset_ids", BenchmarkProtocol.ASSET_ID_FIELDS)

    if (record.containsKey("sample_count")) {
        when (val value = record["sample_count"]) {
            null, BenchmarkProtocol.TBD -> placeholder("sample_count")
            is Number -> {
                val number = value.toDouble()
                if (!number.isFinite() || number % 1.0 != 0.0 || number < 0.0) {
                    invalid("sample_count", "expected a non-negative integer, \"TBD\" or null")
                } else if (number == 0.0) {
                    placeholder("sample_count")
                } else {
                    supplied("sample_count", number.toLong().toString())
                }
            }
            else -> invalid("sample_count", "expected a non-negative integer, \"TBD\" or null")
        }
    }

    if (record.containsKey("latency_ms")) {
        val latency = record["latency_ms"]
        if (latency !is Map<*, *>) {
            invalid("latency_ms", "expected an object")
        } else {
            BenchmarkProtocol.LATENCY_FIELDS.forEach { key ->
                val path = "latency_ms.$key"
                if (!latency.containsKey(key)) {
                    missing(path)
                    return@forEach
                }
                when (val value = latency[key]) {
                    null, BenchmarkProtocol.TBD -> placeholder(path)
                    is Number -> {
                        val number = value.toDouble()
                        if (number.isFinite() && number >= 0.0) {
                            supplied(path, "${formatMs(number)} ms")
                        } else {
                            invalid(path, "expected a finite non-negative number, \"TBD\" or null")
                        }
                    }
                    else -> invalid(path, "expected a finite non-negative number, \"TBD\" or null")
                }
            }

            val rawPath = "latency_ms.${BenchmarkProtocol.RAW_SAMPLES_FIELD}"
            val raw = latency[BenchmarkProtocol.RAW_SAMPLES_FIELD]
            when {
                !latency.containsKey(BenchmarkProtocol.RAW_SAMPLES_FIELD) -> missing(rawPath)
                raw == null || raw == BenchmarkProtocol.TBD -> placeholder(rawPath)
                raw is List<*> && raw.isEmpty() -> placeholder(rawPath)
                raw is List<*> && raw.all { it is Number && it.toDouble().isFinite() && it.toDouble() >= 0.0 } ->
                    supplied(rawPath, "${raw.size} raw sample(s)")
                else -> invalid(rawPath, "expected an array of finite non-negative millisecond values, [], \"TBD\" or null")
            }

            val count = record["sample_count"] as? Number
            if (count != null && raw is List<*> && raw.isNotEmpty() && count.toInt() != raw.size) {
                errors += "sample_count (${count.toInt()}) does not match $rawPath size (${raw.size})"
            }
            if (raw is List<*> && raw.isEmpty() &&
                BenchmarkProtocol.LATENCY_FIELDS.any { latency[it] is Number }
            ) {
                errors += "latency statistics were supplied while $rawPath is empty; attach the raw samples"
            }
        }
    }

    return BenchmarkValidation(statuses, errors)
}

/** Human-readable report that separates supplied measurements from TBD states. */
fun formatBenchmarkReport(
    record: Map<*, *>,
    validation: BenchmarkValidation = validateBenchmarkRecord(record),
): String = buildString {
    appendLine("DEVICE BENCHMARK PROTOCOL REPORT")
    appendLine("Validation only: this helper never runs a device, app, model or benchmark.")
    appendLine("Source: operator-supplied measurements only; no device result is collected here.")
    appendLine(
        if (validation.readyForReview) {
            "Status: SUPPLIED MEASUREMENTS READY FOR OPERATOR REVIEW (not verified by this helper)"
        } else {
            "Status: INCOMPLETE: TBD / unmeasured; no device benchmark result claimed"
        }
    )
    appendLine()

    appendLine("SUPPLIED FIELDS (operator measurements):")
    val supplied = validation.fields.filter { it.state == FieldState.SUPPLIED }
    if (supplied.isEmpty()) appendLine("  none") else supplied.forEach {
        appendLine("  ${it.field}: ${it.value}")
    }
    appendLine()

    appendLine("TBD / UNMEASURED FIELDS (no value supplied):")
    val tbd = validation.fields.filter { it.state == FieldState.TBD }
    if (tbd.isEmpty()) appendLine("  none") else tbd.forEach {
        appendLine("  ${it.field}: TBD / unmeasured")
    }
    appendLine()

    val broken = validation.fields.filter {
        it.state == FieldState.MISSING || it.state == FieldState.INVALID
    }
    appendLine("MISSING / INVALID FIELDS:")
    if (broken.isEmpty()) appendLine("  none") else broken.forEach {
        appendLine("  ${it.field}: ${it.state}${it.value?.let { reason -> " ($reason)" }.orEmpty()}")
    }
    if (validation.errors.isNotEmpty()) {
        appendLine()
        appendLine("VALIDATION ERRORS:")
        validation.errors.forEach { appendLine("  $it") }
    }
    appendLine()
    appendLine("Interpretation: these values describe only the supplied record; they are not")
    appendLine("app, device or model results established by this repository.")
}

private fun isIsoTimestamp(value: String): Boolean =
    runCatching { Instant.parse(value) }.isSuccess ||
        runCatching { OffsetDateTime.parse(value) }.isSuccess

private fun formatMs(value: Double): String = String.format(Locale.US, "%.3f", value)
