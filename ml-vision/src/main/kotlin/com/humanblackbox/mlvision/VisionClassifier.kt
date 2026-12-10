package com.humanblackbox.mlvision

import android.content.Context
import android.content.res.AssetFileDescriptor
import com.humanblackbox.core.CLASS_COUNT
import com.humanblackbox.core.CLASS_LABELS
import com.humanblackbox.core.ClassProbability
import com.humanblackbox.core.Detection
import com.humanblackbox.core.Modality
import com.humanblackbox.sensors.VisionFrame
import org.tensorflow.lite.Interpreter
import java.io.FileInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.channels.FileChannel
import kotlin.math.abs
import kotlin.math.exp
import kotlin.system.measureNanoTime

/**
 * SSD MobileNet V2 FPNLite detector + MoveNet Lightning keypoints, followed by
 * a lightweight temporal head (keypoint smoothing + transition features, no
 * optical flow).
 *
 * Detector input: `[1, 320, 320, 3]` float32 RGB in [0,1].
 * Pose input:     `[1, 320, 320, 3]` float32 RGB in [0,1].
 * Temporal head:  `[1, 10, 46]` float32: the last ten frame features (17
 * smoothed xy keypoints plus 12 transition deltas for head, shoulders,
 * elbows and hips). The window is padded with the first vector at the start
 * of a sequence.
 * Output:         `[1, CLASS_COUNT + 1]` float32 (last logit = unknown).
 *
 * Vision is user-disableable and frames are skipped dynamically to hold 5-15 FPS.
 */
class VisionClassifier(
    private val detector: Interpreter,
    private val pose: Interpreter,
    private val temporalHead: Interpreter,
    override val modelVersion: String = DEFAULT_MODEL_VERSION,
) {
    val modality: Modality = Modality.VISION

    private val smoothed = FloatArray(KEYPOINTS * 3)
    private var previous = FloatArray(KEYPOINTS * 3)

    /** Ring buffer of the last [WINDOW] frame features, oldest first when read. */
    private val history = Array(WINDOW) { FloatArray(FEATURE_DIM) }
    private var historyCount = 0
    private var historyNext = 0
    private val windowInput = Array(1) { Array(WINDOW) { FloatArray(FEATURE_DIM) } }

    fun classify(frame: VisionFrame, fps: Int = 10): Detection {
        require(fps in 5..15) { "fps must be within 5..15" }
        val rgb = normalise(frame)
        val boxes = Array(1) { Array(MAX_BOXES) { FloatArray(6) } }
        val keypoints = Array(1) { FloatArray(KEYPOINTS * 3) } // x, y, score
        val elapsedNs = measureNanoTime {
            detector.run(arrayOf(rgb), boxes)
            pose.run(arrayOf(rgb), keypoints)
        }
        val features = temporalFeatures(keypoints[0])
        val window = windowOf(features)
        val logits = Array(1) { FloatArray(CLASS_COUNT + 1) }
        temporalHead.run(window, logits)
        val probs = softmax(logits[0])
        return Detection(
            modality = modality,
            probabilities = CLASS_LABELS.mapIndexed { i, label -> ClassProbability(label, probs[i]) },
            unknownProbability = probs[CLASS_COUNT],
            latencyMs = elapsedNs / 1_000_000f,
            modelVersion = modelVersion,
            timestampMs = frame.timestampMs,
        )
    }

    private fun normalise(frame: VisionFrame): FloatArray {
        require(frame.width == INPUT_SIZE && frame.height == INPUT_SIZE)
        val out = FloatArray(INPUT_SIZE * INPUT_SIZE * 3)
        frame.argb.forEachIndexed { i, pixel ->
            val base = i * 3
            out[base] = ((pixel shr 16) and 0xFF) / 255f
            out[base + 1] = ((pixel shr 8) and 0xFF) / 255f
            out[base + 2] = (pixel and 0xFF) / 255f
        }
        return out
    }

    private fun temporalFeatures(raw: FloatArray): FloatArray {
        for (i in smoothed.indices) {
            val value = if (i % 3 == 2) raw.getOrElse(i) { 0f }
            else raw.getOrElse(i / 3 * 3 + i % 3) { 0f }
            smoothed[i] = SMOOTHING * smoothed[i] + (1 - SMOOTHING) * value
        }
        // Repack xy pairs (drop confidence) then append transition deltas.
        val deltas = listOf(0, 5, 6, 7, 11, 12) // head, shoulders, elbows, hips
        val out = FloatArray(KEYPOINTS * 2 + 2 * deltas.size)
        var cursor = 0
        for (k in 0 until KEYPOINTS) {
            out[cursor++] = smoothed[k * 3]
            out[cursor++] = smoothed[k * 3 + 1]
        }
        deltas.forEach { k ->
            out[cursor++] = abs(smoothed[k * 3] - previous.getOrElse(k * 3) { smoothed[k * 3] })
            out[cursor++] = abs(smoothed[k * 3 + 1] - previous.getOrElse(k * 3 + 1) { smoothed[k * 3 + 1] })
        }
        previous = smoothed.copyOf()
        return out
    }

    /**
     * Appends [features] to the ring buffer and returns a chronological
     * `[1, WINDOW, FEATURE_DIM]` window. Until [WINDOW] frames have been seen,
     * the front of the window repeats the earliest vector, matching the
     * trainer's sequence-start padding.
     */
    private fun windowOf(features: FloatArray): Array<Array<FloatArray>> {
        features.copyInto(history[historyNext])
        historyNext = (historyNext + 1) % WINDOW
        if (historyCount < WINDOW) historyCount++
        val oldest = if (historyCount < WINDOW) 0 else historyNext
        val pad = WINDOW - historyCount
        val dst = windowInput[0]
        for (t in 0 until WINDOW) {
            val source = if (t < pad) history[oldest]
            else history[(oldest + t - pad) % WINDOW]
            source.copyInto(dst[t])
        }
        return windowInput
    }

    private fun softmax(logits: FloatArray): FloatArray {
        val max = logits.maxOrNull() ?: 0f
        val exps = FloatArray(logits.size) { exp(logits[it] - max) }
        val sum = exps.sum()
        return FloatArray(exps.size) { exps[it] / sum }
    }

    fun close() {
        detector.close(); pose.close(); temporalHead.close()
    }

    companion object {
        const val INPUT_SIZE = 320
        const val KEYPOINTS = 17
        const val MAX_BOXES = 20
        const val WINDOW = 10
        const val FEATURE_DIM = KEYPOINTS * 2 + 12
        private const val SMOOTHING = 0.65f
        private const val DEFAULT_MODEL_VERSION = "vision-ssd-mobilenetv2-movenet-temporal-f32"

        /**
         * Loads all three optional bundled models; returns null if any is absent
         * or invalid, releasing any interpreters already opened.
         */
        fun fromAsset(
            context: Context,
            detectorPath: String = "models/vision_detector.tflite",
            posePath: String = "models/vision_pose.tflite",
            temporalPath: String = "models/vision_temporal.tflite",
            modelVersion: String? = null,
        ): VisionClassifier? {
            val interpreters = listOf(detectorPath, posePath, temporalPath)
                .map { path -> loadInterpreter(context, path) }
            val (detector, pose, temporal) = interpreters
            if (detector == null || pose == null || temporal == null) {
                closeAll(interpreters.filterNotNull())
                return null
            }
            return VisionClassifier(detector, pose, temporal, modelVersion ?: DEFAULT_MODEL_VERSION)
        }

        private fun loadInterpreter(context: Context, assetPath: String): Interpreter? {
            var descriptor: AssetFileDescriptor? = null
            try {
                val fd = context.assets.openFd(assetPath)
                descriptor = fd
                return FileInputStream(fd.fileDescriptor).use { stream ->
                    val buffer: ByteBuffer = stream.channel.map(
                        FileChannel.MapMode.READ_ONLY,
                        fd.startOffset,
                        fd.length,
                    )
                    Interpreter(buffer)
                }
            } catch (e: IOException) {
                return null
            } catch (e: RuntimeException) {
                return null
            } finally {
                try {
                    descriptor?.close()
                } catch (e: IOException) {
                    // Closing an already-consumed optional asset is not fatal.
                }
            }
        }

        private fun closeAll(interpreters: List<Interpreter>) {
            interpreters.forEach { interpreter ->
                try {
                    interpreter.close()
                } catch (e: RuntimeException) {
                    // Best-effort cleanup of a partially loaded optional model set.
                }
            }
        }
    }
}
