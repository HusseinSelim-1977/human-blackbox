package com.humanblackbox.localruntime

import android.content.Context
import com.humanblackbox.core.Action
import com.humanblackbox.core.AdapterStatus
import com.humanblackbox.core.CouncilMessage
import com.humanblackbox.core.HardwareLink
import com.humanblackbox.core.LinkStatus
import com.humanblackbox.core.LocalModelRuntime
import com.humanblackbox.core.ModelThought
import com.humanblackbox.core.RuntimeBackend
import com.humanblackbox.core.RuntimeBenchmark
import com.humanblackbox.core.RuntimeSnapshot
import com.humanblackbox.core.clamp01
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.ArrayDeque
import java.util.Locale
import kotlin.math.ceil
import kotlin.math.sqrt

/*
 * DETERMINISTIC LOCAL HEURISTIC — NOT A TRAINED MODEL.
 *
 * Every "thought", council message, decision and benchmark below is produced by
 * fixed rules over locally supplied camera/audio/IMU values. Timings measure the
 * wall-clock cost of those rules (System.nanoTime), not neural inference. No
 * accuracy, detection quality or benchmark result is claimed anywhere here.
 */

private const val WINDOW_SIZE = 64
private const val COUNCIL_LIMIT = 32
private const val HEURISTIC_STATUS = "LOCAL_RULE_TIMING_NO_MODEL_INFERENCE"
private const val HEURISTIC_LABEL = "deterministic local heuristic (no trained model, no accuracy claim)"

private data class AgentSpec(val name: String, val avatar: String, val model: String)

private val AGENTS = listOf(
    AgentSpec("Audio rule agent", "AUD", "AUD_LOCAL_HEURISTIC"),
    AgentSpec("Motion rule agent", "MOT", "MOT_LOCAL_HEURISTIC"),
    AgentSpec("Vision rule agent", "VIS", "VIS_LOCAL_HEURISTIC"),
    AgentSpec("Fusion rule agent", "FUS", "FUS_LOCAL_HEURISTIC"),
)

private data class AgentOutput(val spec: AgentSpec, val thought: ModelThought)

private enum class Source { INPUT, MANUAL_SOS, START, STOP }

/**
 * Deterministic, in-process implementation of [LocalModelRuntime]. Optional
 * [bindings] describe loaded interpreters but never alter the rule outputs:
 * adapter inputs are scalar levels, not tensor batches.
 */
class HeuristicLocalModelRuntime(
    private val bindings: LocalModelBindings = LocalModelBindings.heuristic(),
) : LocalModelRuntime {

    private val lock = Any()
    private val _snapshot = MutableStateFlow(idleSnapshot())
    override val snapshot: StateFlow<RuntimeSnapshot> = _snapshot.asStateFlow()

    private val councilHistory = ArrayDeque<CouncilMessage>()
    private val latencyWindows: Map<String, ArrayDeque<Double>> =
        AGENTS.associate { it.model to ArrayDeque<Double>() }

    @Volatile
    private var running = false
    private var cameraAvailable = false
    private var audioLevel = 0f
    private var imuLevel = 0f
    private var adapterLinks: AdapterStatus? = null

    private val backend: RuntimeBackend
        get() = if (bindings.hasLoadedModel) RuntimeBackend.LOCAL_MODEL_ASSETS else RuntimeBackend.HEURISTIC_FALLBACK

    private val ruleLabel: String
        get() = if (bindings.hasLoadedModel) {
            "local rules only; ${bindings.loadedCount} local model interpreter(s) loaded but no tensor input supplied"
        } else {
            HEURISTIC_LABEL
        }

    override fun start() {
        synchronized(lock) {
            running = true
        }
        emit(Source.START)
    }

    override fun stop() {
        synchronized(lock) {
            running = false
            cameraAvailable = false
            audioLevel = 0f
            imuLevel = 0f
            adapterLinks = null
        }
        emit(Source.STOP)
    }

    override fun onCameraFrame(available: Boolean) {
        synchronized(lock) { cameraAvailable = available }
        emit(Source.INPUT)
    }

    override fun onAudioLevel(level: Float) {
        synchronized(lock) { audioLevel = clamp01(level) }
        emit(Source.INPUT)
    }

    override fun onImuMotion(level: Float) {
        synchronized(lock) { imuLevel = clamp01(level) }
        emit(Source.INPUT)
    }

    /** Stores real sensor link state; the next emitted snapshot publishes it. */
    override fun onAdapterStatuses(status: AdapterStatus) {
        synchronized(lock) { adapterLinks = status }
    }

    /** Manual trigger bypasses all heuristics and uses core MANUAL_SOS semantics. */
    override fun manualSos() {
        emit(Source.MANUAL_SOS)
    }

    private fun emit(source: Source) {
        synchronized(lock) {
            val thinkStart = System.nanoTime()

            val outputs = if (source == Source.INPUT || source == Source.START) {
                buildAgentOutputs()
            } else {
                emptyList()
            }
            val thoughts = outputs.map { it.thought }
            val messages = outputs.map { output ->
                CouncilMessage(
                    agent = output.spec.name,
                    avatar = output.spec.avatar,
                    text = output.thought.text,
                    timestampMs = System.currentTimeMillis(),
                )
            }
            if (messages.isNotEmpty()) {
                councilHistory.addAll(messages)
                while (councilHistory.size > COUNCIL_LIMIT) councilHistory.removeFirst()
            }
            val thinkMs = elapsedMs(thinkStart)

            val respondStart = System.nanoTime()
            val (decisionText, responseText) = textsFor(source)
            val respondMs = elapsedMs(respondStart)

            val adapters = buildAdapters()
            _snapshot.value = RuntimeSnapshot(
                connection = buildConnection(adapters),
                adapters = adapters,
                thoughts = thoughts,
                council = councilHistory.toList(),
                benchmarks = buildBenchmarks(),
                decisionText = decisionText,
                responseText = responseText,
                thinkMs = thinkMs.toLong(),
                respondMs = respondMs.toLong(),
                timestampMs = System.currentTimeMillis(),
                backend = backend,
                modelStatuses = bindings.statuses,
            )
        }
    }

    private fun buildAgentOutputs(): List<AgentOutput> {
        val fused = (audioLevel + imuLevel + if (cameraAvailable) 1f else 0f) / 3f
        return AGENTS.map { agent ->
            val start = System.nanoTime()
            val (text, ruleStrength) = when (agent.avatar) {
                "AUD" -> "Audio level ${format(audioLevel)} (${band(audioLevel)}); fixed local threshold rule." to audioLevel
                "MOT" -> "IMU motion ${format(imuLevel)} (${band(imuLevel)}); fixed local threshold rule." to imuLevel
                "VIS" -> "Camera frame ${if (cameraAvailable) "present" else "absent"}; local presence rule, no visual inference." to
                    if (cameraAvailable) 1f else 0f
                else -> "Fused local signal ${format(fused)} from camera/audio/IMU rules; not a model output." to fused
            }
            val elapsed = elapsedMs(start)
            val window = latencyWindows.getValue(agent.model)
            window.addLast(elapsed)
            while (window.size > WINDOW_SIZE) window.removeFirst()
            AgentOutput(
                spec = agent,
                thought = ModelThought(
                    model = agent.model,
                    text = text,
                    // Rule strength only; this is NOT a calibrated model probability.
                    confidence = clamp01(ruleStrength),
                    latencyMs = elapsed.toLong(),
                ),
            )
        }
    }

    private fun textsFor(source: Source): Pair<String, String> = when (source) {
        Source.MANUAL_SOS -> {
            val tag = Action.MANUAL_SOS.name
            "$tag — local manual trigger bypassed all heuristics and model assets; no model inference." to
                "Local SOS acknowledged ($tag). Local-only manual path; model load state is irrelevant."
        }
        Source.STOP -> "STOPPED — local heuristic runtime inactive." to
            "Runtime stopped; no local evaluation performed."
        else -> {
            val fused = (audioLevel + imuLevel + if (cameraAvailable) 1f else 0f) / 3f
            val label = when {
                fused >= 0.75f -> "ELEVATED_LOCAL_SIGNAL"
                fused >= 0.40f -> "MODERATE_LOCAL_SIGNAL"
                else -> "NORMAL_LOCAL_SIGNAL"
            }
            "$label — rule score ${format(fused)}; $ruleLabel." to
                "Local-only response derived from camera/audio/IMU rules ($ruleLabel)."
        }
    }

    private fun buildAdapters(): AdapterStatus {
        if (!running) {
            val stopped = HardwareLink("stopped", LinkStatus.UNKNOWN, "runtime not running")
            return AdapterStatus(stopped, stopped, stopped, stopped)
        }
        adapterLinks?.let { return it }
        val camera = HardwareLink(
            name = "camera",
            status = if (cameraAvailable) LinkStatus.ONLINE else LinkStatus.OFFLINE,
            detail = if (cameraAvailable) "frame supplied to local rule" else "no frame supplied",
        )
        val microphone = HardwareLink(
            name = "microphone",
            status = if (audioLevel > 0f) LinkStatus.ONLINE else LinkStatus.OFFLINE,
            detail = if (audioLevel > 0f) "local level ${format(audioLevel)}" else "no audio level supplied",
        )
        val imu = HardwareLink(
            name = "imu",
            status = if (imuLevel > 0f) LinkStatus.ONLINE else LinkStatus.OFFLINE,
            detail = if (imuLevel > 0f) "local motion ${format(imuLevel)}" else "no motion level supplied",
        )
        val onlineCount = listOf(camera, microphone, imu).count { it.status == LinkStatus.ONLINE }
        val fusionStatus = when (onlineCount) {
            0 -> LinkStatus.OFFLINE
            1 -> LinkStatus.UNKNOWN
            else -> LinkStatus.ONLINE
        }
        val fusion = HardwareLink(
            name = "fusion",
            status = fusionStatus,
            detail = "$onlineCount/3 local adapters available; rule-based, no model",
        )
        return AdapterStatus(camera, microphone, imu, fusion)
    }

    private fun buildConnection(adapters: AdapterStatus): LinkStatus {
        if (!running) return LinkStatus.UNKNOWN
        val anyOnline = listOf(adapters.camera, adapters.microphone, adapters.imu)
            .any { it.status == LinkStatus.ONLINE }
        return if (anyOnline) LinkStatus.ONLINE else LinkStatus.OFFLINE
    }

    /**
     * Rolling statistics over wall-clock rule evaluation, never model inference.
     * z-score uses the population standard deviation of the bounded window.
     */
    private fun buildBenchmarks(): List<RuntimeBenchmark> = AGENTS.map { agent ->
        val window = latencyWindows.getValue(agent.model)
        val samples = window.toList()
        if (samples.isEmpty()) {
            RuntimeBenchmark(agent.model, 0.0, 0.0, 0.0, HEURISTIC_STATUS)
        } else {
            val mean = samples.average()
            val sorted = samples.sorted()
            val p95 = sorted[ceil(0.95 * (sorted.size - 1)).toInt().coerceIn(0, sorted.size - 1)]
            val variance = samples.sumOf { value -> (value - mean) * (value - mean) } / samples.size
            val deviation = sqrt(variance)
            val zScore = if (deviation == 0.0) 0.0 else (samples.last() - mean) / deviation
            RuntimeBenchmark(agent.model, mean, p95, zScore, HEURISTIC_STATUS)
        }
    }

    private fun idleSnapshot(): RuntimeSnapshot {
        val idle = HardwareLink("not-started", LinkStatus.UNKNOWN, "runtime not started")
        return RuntimeSnapshot(
            connection = LinkStatus.UNKNOWN,
            adapters = AdapterStatus(idle, idle, idle, idle),
            thoughts = emptyList(),
            council = emptyList(),
            benchmarks = emptyList(),
            decisionText = "IDLE — local heuristic runtime not started.",
            responseText = "No local evaluation yet ($ruleLabel).",
            thinkMs = 0L,
            respondMs = 0L,
            timestampMs = System.currentTimeMillis(),
            backend = backend,
            modelStatuses = bindings.statuses,
        )
    }
}

private fun elapsedMs(startNanos: Long): Double = (System.nanoTime() - startNanos) / 1_000_000.0

private fun format(value: Float): String = String.format(Locale.US, "%.2f", value)

private fun band(level: Float): String = when {
    level < 0.15f -> "quiet"
    level < 0.45f -> "low"
    level < 0.75f -> "elevated"
    else -> "high"
}

/** Pure heuristic runtime; no asset lookup, context or model dependency. */
fun createLocalModelRuntime(): LocalModelRuntime = HeuristicLocalModelRuntime()

/**
 * Bind a Compose frontend to the local runtime and attempt to load bundled
 * TFLite assets. Missing or broken assets leave the deterministic heuristic
 * active; every load outcome is reported in [RuntimeSnapshot.modelStatuses].
 */
fun createLocalModelRuntime(
    context: Context,
    assets: LocalModelAssets = LocalModelAssets(),
): LocalModelRuntime = HeuristicLocalModelRuntime(
    LocalModelLoader(context.applicationContext, assets).load(),
)
