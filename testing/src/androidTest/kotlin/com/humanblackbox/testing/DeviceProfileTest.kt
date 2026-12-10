package com.humanblackbox.testing

import android.os.Build
import android.os.Process
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.humanblackbox.core.ClassProbability
import com.humanblackbox.core.Detection
import com.humanblackbox.core.EVENT_CLASSES
import com.humanblackbox.core.Modality
import com.humanblackbox.core.ModalityClassifier
import java.io.File
import java.time.OffsetDateTime
import kotlin.math.ceil
import org.json.JSONObject
import org.junit.Assert.assertTrue
import org.junit.Assume
import org.junit.Ignore
import org.junit.Test
import org.junit.runner.RunWith

/**
 * On-device profile harness.
 *
 * These tests only record wall-clock and `Runtime` values measured inside the
 * instrumented test process on the operator's device. They never fabricate a
 * measurement and never assert a performance number unless the operator
 * supplies a budget via instrumentation arguments. Each run writes a JSON
 * record under the target app's external files directory.
 *
 * Not compiled in this checkout: no Android SDK, Gradle distribution or device
 * is present. Run with a supported toolchain and a connected target device.
 */
@RunWith(AndroidJUnit4::class)
class DeviceProfileTest {
    private val classifier = ProbeClassifier()
    private val input = FloatArray(INPUT_SIZE) { index -> (index % 17) * 0.01f }

    @Test
    fun coldStartLatency() {
        val beforeBytes = usedMemoryBytes()
        // Real process clock: elapsed time since this test process started.
        val processStartToProbeMs =
            (SystemClock.uptimeMillis() - Process.getStartUptimeMillis()).toDouble()
        val startNanos = System.nanoTime()
        classifier.classify(input)
        val firstInvocationMs = (System.nanoTime() - startNanos) / 1_000_000.0
        val afterBytes = usedMemoryBytes()

        assertTrue("first invocation time must be finite", firstInvocationMs.isFinite())
        assertTrue("first invocation time must be non-negative", firstInvocationMs >= 0.0)

        val record = baseRecord("cold_start")
            .put("iterations", 1)
            .put("warmups", 0)
            .put(
                "cold_start_source",
                "instrumented test process start to first classify call; not an app launch",
            )
            .put("process_start_to_probe_ms", processStartToProbeMs)
            .put(
                "latency_ms",
                JSONObject()
                    .put("p50_ms", firstInvocationMs)
                    .put("p95_ms", firstInvocationMs)
                    .put("min_ms", firstInvocationMs)
                    .put("max_ms", firstInvocationMs)
                    .put("mean_ms", firstInvocationMs),
            )
            .put("memory_bytes", memoryRecord(beforeBytes, afterBytes))
        writeRecord("cold-start", record)
    }

    @Test
    fun steadyStateP95WithinOperatorBudget() {
        val budgetMs = InstrumentationRegistry.getArguments()
            .getString(BUDGET_ARG)
            ?.trim()
            ?.toDoubleOrNull()
            ?: 0.0
        Assume.assumeTrue(
            "No operator budget supplied via -e $BUDGET_ARG=<ms>; arbitrary budget assertions are disabled.",
            budgetMs > 0.0,
        )

        val beforeBytes = usedMemoryBytes()
        repeat(WARMUPS) { classifier.classify(input) }
        val samples = ArrayList<Double>(ITERATIONS)
        for (iteration in 0 until ITERATIONS) {
            val startNanos = System.nanoTime()
            classifier.classify(input)
            samples += (System.nanoTime() - startNanos) / 1_000_000.0
        }
        val afterBytes = usedMemoryBytes()
        val ordered = samples.sorted()

        val record = baseRecord("steady_state")
            .put("iterations", ordered.size)
            .put("warmups", WARMUPS)
            .put("budget_ms", budgetMs)
            .put("budget_source", "instrumentation argument $BUDGET_ARG")
            .put(
                "latency_ms",
                JSONObject()
                    .put("p50_ms", percentile(ordered, 0.50))
                    .put("p95_ms", percentile(ordered, 0.95))
                    .put("min_ms", ordered.first())
                    .put("max_ms", ordered.last())
                    .put("mean_ms", ordered.average()),
            )
            .put("memory_bytes", memoryRecord(beforeBytes, afterBytes))
        writeRecord("steady-state", record)

        assertTrue(
            "measured p95 ${percentile(ordered, 0.95)} ms exceeds operator budget $budgetMs ms",
            percentile(ordered, 0.95) <= budgetMs,
        )
    }

    @Test
    @Ignore("requires operator device")
    fun thermalBatterySoak() {
        // Placeholder for the 10-minute soak in docs/EVALUATION_PLAN.md step 6.
        // It records latency and process memory only; battery drain and thermal
        // throttling must come from operator-supplied dumpsys exports because
        // they are not readable from an in-process test.
        val sampledMs = mutableListOf<Double>()
        val beforeBytes = usedMemoryBytes()
        val start = SystemClock.elapsedRealtime()
        while (SystemClock.elapsedRealtime() - start < SOAK_MS) {
            val iterationStart = System.nanoTime()
            classifier.classify(input)
            sampledMs += (System.nanoTime() - iterationStart) / 1_000_000.0
            Thread.sleep(SOAK_SAMPLE_INTERVAL_MS)
        }
        val afterBytes = usedMemoryBytes()
        val ordered = sampledMs.sorted()

        val record = baseRecord("thermal_battery_soak")
            .put("iterations", ordered.size)
            .put("duration_ms", SOAK_MS)
            .put("battery_and_thermal_source", "operator-supplied dumpsys exports (not collected here)")
            .put(
                "latency_ms",
                JSONObject()
                    .put("p50_ms", percentile(ordered, 0.50))
                    .put("p95_ms", percentile(ordered, 0.95))
                    .put("min_ms", ordered.first())
                    .put("max_ms", ordered.last())
                    .put("mean_ms", ordered.average()),
            )
            .put("memory_bytes", memoryRecord(beforeBytes, afterBytes))
        writeRecord("thermal-battery-soak", record)
    }

    private fun baseRecord(runKind: String): JSONObject {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        return JSONObject()
            .put("schema_version", PROFILE_SCHEMA_VERSION)
            .put("record_id", "$runKind-${System.currentTimeMillis()}")
            .put("run_kind", runKind)
            .put("status", "MEASURED")
            .put("source_label", "instrumented test process; not an app benchmark")
            .put("captured_at", OffsetDateTime.now().toString())
            .put("device_model", Build.MODEL)
            .put("device_manufacturer", Build.MANUFACTURER)
            .put("os_version", "Android ${Build.VERSION.RELEASE} (SDK ${Build.VERSION.SDK_INT})")
            .put("package_name", context.packageName)
            .put("classifier", classifier.modelVersion)
    }

    private fun memoryRecord(beforeBytes: Long, afterBytes: Long): JSONObject =
        JSONObject()
            .put("used_before_bytes", beforeBytes)
            .put("used_after_bytes", afterBytes)
            .put("delta_bytes", afterBytes - beforeBytes)
            .put("max_bytes", Runtime.getRuntime().maxMemory())

    private fun usedMemoryBytes(): Long {
        val runtime = Runtime.getRuntime()
        return runtime.totalMemory() - runtime.freeMemory()
    }

    private fun writeRecord(name: String, record: JSONObject): File {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val external = context.getExternalFilesDir(null)
            ?: throw AssertionError("external files directory is unavailable on this device")
        val directory = File(external, "device-profile")
        check(directory.isDirectory || directory.mkdirs()) {
            "cannot create device-profile directory: $directory"
        }
        val safeName = name.replace(Regex("[^A-Za-z0-9._-]"), "_")
        val file = File(directory, "${System.currentTimeMillis()}-$safeName.json")
        file.writeText(record.toString(2), Charsets.UTF_8)
        return file
    }

    /**
     * Nearest-rank percentile over the raw measured samples, matching
     * BenchmarkResult/benchmark.py: p95 index = ceil(0.95 * n) - 1.
     */
    private fun percentile(sorted: List<Double>, quantile: Double): Double =
        sorted[(ceil(sorted.size * quantile).toInt() - 1).coerceIn(sorted.indices)]

    /** Deterministic in-process probe; it is not a trained or shipped model. */
    private class ProbeClassifier : ModalityClassifier {
        override val modality: Modality = Modality.AUDIO
        override val modelVersion: String = "test-probe-not-a-model"

        @Suppress("UNUSED_PARAMETER")
        override fun classify(input: FloatArray): Detection {
            val probabilities = EVENT_CLASSES.mapIndexed { index, label ->
                ClassProbability(label, if (index == EVENT_CLASSES.lastIndex) 0.9f else 0.01f)
            }
            return Detection(
                modality = modality,
                probabilities = probabilities,
                unknownProbability = 0.09f,
                latencyMs = 0f,
                modelVersion = modelVersion,
                timestampMs = System.currentTimeMillis(),
            )
        }
    }

    private companion object {
        const val PROFILE_SCHEMA_VERSION = "device-profile-1.0.0"
        const val BUDGET_ARG = "stage1_p95_budget_ms"
        const val ITERATIONS = 50
        const val WARMUPS = 5
        const val INPUT_SIZE = 128
        const val SOAK_MS = 10 * 60 * 1000L
        const val SOAK_SAMPLE_INTERVAL_MS = 1_000L
    }
}
