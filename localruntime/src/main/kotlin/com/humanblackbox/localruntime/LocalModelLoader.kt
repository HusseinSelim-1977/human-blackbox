package com.humanblackbox.localruntime

import android.content.Context
import com.humanblackbox.core.Modality
import com.humanblackbox.core.RuntimeModelState
import com.humanblackbox.core.RuntimeModelStatus
import com.humanblackbox.mlaudio.AudioClassifier
import com.humanblackbox.mlfusion.FusionEngine
import com.humanblackbox.mlmotion.MotionClassifier
import com.humanblackbox.mlvision.VisionClassifier

/** Default bundled asset paths; each head stays optional and independently loadable. */
data class LocalModelAssets(
    val audioPath: String = "models/audio.tflite",
    val motionPath: String = "models/motion.tflite",
    val visionDetectorPath: String = "models/vision_detector.tflite",
    val visionPosePath: String = "models/vision_pose.tflite",
    val visionTemporalPath: String = "models/vision_temporal.tflite",
    val fusionPath: String = "models/fusion.tflite",
)

/**
 * Loaded interpreters plus load-only statuses. The dashboard supplies scalar
 * adapter levels, not tensor inputs, so no classifier is invoked here and no
 * inference latency or probability is derived from a loaded interpreter.
 */
data class LocalModelBindings(
    val audio: AudioClassifier?,
    val motion: MotionClassifier?,
    val vision: VisionClassifier?,
    val fusion: FusionEngine?,
    val statuses: List<RuntimeModelStatus>,
) {
    val loadedCount: Int
        get() = statuses.count { it.state == RuntimeModelState.LOCAL_MODEL_LOADED }

    val hasLoadedModel: Boolean get() = loadedCount > 0

    companion object {
        fun heuristic(): LocalModelBindings = LocalModelBindings(
            audio = null,
            motion = null,
            vision = null,
            fusion = null,
            statuses = listOf(
                RuntimeModelStatus(
                    modality = Modality.AUDIO,
                    state = RuntimeModelState.HEURISTIC_FALLBACK,
                    version = null,
                    detail = "no local model asset bound; deterministic local rule",
                ),
                RuntimeModelStatus(
                    modality = Modality.MOTION,
                    state = RuntimeModelState.HEURISTIC_FALLBACK,
                    version = null,
                    detail = "no local model asset bound; deterministic local rule",
                ),
                RuntimeModelStatus(
                    modality = Modality.VISION,
                    state = RuntimeModelState.HEURISTIC_FALLBACK,
                    version = null,
                    detail = "no local model asset bound; deterministic local rule",
                ),
                RuntimeModelStatus(
                    modality = Modality.FUSION,
                    state = RuntimeModelState.HEURISTIC_FALLBACK,
                    version = null,
                    detail = "no local model asset bound; deterministic local rule",
                ),
            ),
        )
    }
}

/** Reads only bundled asset metadata; no asset is copied, persisted or uploaded. */
internal class LocalModelLoader(
    private val context: Context,
    private val assets: LocalModelAssets = LocalModelAssets(),
) {
    fun load(): LocalModelBindings {
        val audio = attempt(
            path = assets.audioPath,
            present = hasAsset(assets.audioPath),
        ) { path ->
            AudioClassifier.fromAsset(context, path)
        }
        val motion = attempt(
            path = assets.motionPath,
            present = hasAsset(assets.motionPath),
        ) { path ->
            MotionClassifier.fromAsset(context, path)
        }

        val visionPaths = listOf(
            assets.visionDetectorPath,
            assets.visionPosePath,
            assets.visionTemporalPath,
        )
        val missingVision = visionPaths.filterNot(::hasAsset)
        val vision = if (missingVision.isEmpty()) {
            attempt(
                path = visionPaths.joinToString(),
                present = true,
            ) { _ ->
                VisionClassifier.fromAsset(
                    context,
                    assets.visionDetectorPath,
                    assets.visionPosePath,
                    assets.visionTemporalPath,
                )
            }
        } else {
            LoadAttempt<VisionClassifier>(
                value = null,
                state = RuntimeModelState.HEURISTIC_FALLBACK,
                detail = "missing bundled asset(s): ${missingVision.joinToString()}",
            )
        }

        val fusion = attempt(
            path = assets.fusionPath,
            present = hasAsset(assets.fusionPath),
        ) { path ->
            FusionEngine.fromAsset(context, path)
        }

        return LocalModelBindings(
            audio = audio.value,
            motion = motion.value,
            vision = vision.value,
            fusion = fusion.value,
            statuses = listOf(
                status(Modality.AUDIO, audio) { it.modelVersion },
                status(Modality.MOTION, motion) { it.modelVersion },
                RuntimeModelStatus(
                    modality = Modality.VISION,
                    state = vision.state,
                    version = vision.value?.modelVersion,
                    detail = vision.detail,
                ),
                status(Modality.FUSION, fusion) { it.modelVersion },
            ),
        )
    }

    private fun <T> status(
        modality: Modality,
        attempt: LoadAttempt<T>,
        version: (T) -> String,
    ): RuntimeModelStatus = RuntimeModelStatus(
        modality = modality,
        state = attempt.state,
        version = attempt.value?.let(version),
        detail = attempt.detail,
    )

    private fun <T> attempt(
        path: String,
        present: Boolean,
        load: (String) -> T?,
    ): LoadAttempt<T> {
        if (!present) {
            return LoadAttempt(
                value = null,
                state = RuntimeModelState.HEURISTIC_FALLBACK,
                detail = "missing bundled asset: $path",
            )
        }
        return try {
            val value = load(path)
            if (value == null) {
                LoadAttempt(
                    value = null,
                    state = RuntimeModelState.LOAD_FAILED,
                    detail = "interpreter unavailable for bundled asset: $path",
                )
            } else {
                LoadAttempt(
                    value = value,
                    state = RuntimeModelState.LOCAL_MODEL_LOADED,
                    detail = "interpreter loaded from bundled asset: $path; no tensor input supplied",
                )
            }
        } catch (failure: Throwable) {
            LoadAttempt(
                value = null,
                state = RuntimeModelState.LOAD_FAILED,
                detail = "interpreter load failed (${failure.javaClass.simpleName}): $path",
            )
        }
    }

    private fun hasAsset(path: String): Boolean {
        val separator = path.lastIndexOf('/')
        val directory = if (separator < 0) "" else path.substring(0, separator)
        val fileName = path.substring(separator + 1)
        return context.assets.list(directory)?.contains(fileName) == true
    }

    private data class LoadAttempt<T>(
        val value: T?,
        val state: RuntimeModelState,
        val detail: String,
    )
}
