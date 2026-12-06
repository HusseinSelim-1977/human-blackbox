package com.humanblackbox.core

import kotlinx.coroutines.flow.StateFlow

/**
 * Public contracts for a local, in-process runtime that a Compose frontend can bind to.
 *
 * IMPORTANT: the default implementation supplied by `:localruntime` is a
 * deterministic local heuristic. An optional asset-backed loader may load
 * on-device TFLite interpreters, but the scalar adapter values supplied by this
 * dashboard never drive model inference. All emitted decisions describe local
 * rule evaluation; timings are wall-clock rule timings, not accuracy claims.
 */

enum class LinkStatus { ONLINE, OFFLINE, UNKNOWN }

data class HardwareLink(val name: String, val status: LinkStatus, val detail: String)

data class AdapterStatus(
    val camera: HardwareLink,
    val microphone: HardwareLink,
    val imu: HardwareLink,
    val fusion: HardwareLink,
)

/**
 * One local reasoning step. [confidence] is a heuristic rule weight, not a
 * calibrated probability; [latencyMs] is a wall-clock rule duration, not model
 * inference latency.
 */
data class ModelThought(val model: String, val text: String, val confidence: Float, val latencyMs: Long)

data class CouncilMessage(val agent: String, val avatar: String, val text: String, val timestampMs: Long)

data class RuntimeBenchmark(
    val model: String,
    val meanMs: Double,
    val p95Ms: Double,
    val zScore: Double,
    val status: String,
)

/** Whether any bundled TFLite interpreter was actually loaded for this runtime. */
enum class RuntimeBackend { LOCAL_MODEL_ASSETS, HEURISTIC_FALLBACK }

/** Load state of one modality; never an inference result or an accuracy claim. */
enum class RuntimeModelState { LOCAL_MODEL_LOADED, HEURISTIC_FALLBACK, LOAD_FAILED }

data class RuntimeModelStatus(
    val modality: Modality,
    val state: RuntimeModelState,
    /** Version reported by the loaded helper; null when no interpreter was loaded. */
    val version: String?,
    /** Load-only detail; no probabilities, scores or inference latency. */
    val detail: String,
)

data class RuntimeSnapshot(
    /** Summary of local adapter links; not an internet or cloud reachability claim. */
    val connection: LinkStatus,
    val adapters: AdapterStatus,
    val thoughts: List<ModelThought>,
    val council: List<CouncilMessage>,
    val benchmarks: List<RuntimeBenchmark>,
    val decisionText: String,
    val responseText: String,
    val thinkMs: Long,
    val respondMs: Long,
    val timestampMs: Long,
    val backend: RuntimeBackend = RuntimeBackend.HEURISTIC_FALLBACK,
    val modelStatuses: List<RuntimeModelStatus> = emptyList(),
)

interface LocalModelRuntime {
    val snapshot: StateFlow<RuntimeSnapshot>
    fun start()
    fun stop()
    fun onCameraFrame(available: Boolean)
    fun onAudioLevel(level: Float)
    fun onImuMotion(level: Float)
    /**
     * Authoritative link state from the sensor layer. Levels alone cannot tell a
     * silent-but-live microphone from a disconnected one, so adapters reported
     * here take precedence over level-derived status in the next emitted snapshot.
     * Callers pair this with an input event to publish the new state.
     */
    fun onAdapterStatuses(status: AdapterStatus) = Unit
    fun manualSos()
}
