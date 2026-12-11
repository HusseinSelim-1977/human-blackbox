package com.humanblackbox.mlaudio

import android.content.Context
import android.content.res.AssetFileDescriptor
import com.humanblackbox.core.CLASS_COUNT
import com.humanblackbox.core.CLASS_LABELS
import com.humanblackbox.core.Detection
import com.humanblackbox.core.EventType
import com.humanblackbox.core.Modality
import com.humanblackbox.core.ModalityClassifier
import org.tensorflow.lite.Interpreter
import java.io.FileInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.channels.FileChannel
import kotlin.system.measureNanoTime

/**
 * Perch/EfficientAT-style embedding + calibrated custom head.
 *
 * Input tensor:  `[1, 96, 64, 1]` float32 log-mel spectrogram
 * (960 ms window at 16 kHz -> 96 frames of 10 ms, 64 mel bands).
 * Output tensor: `[1, CLASS_COUNT + 1]` float32; last logit is unknown.
 * Both INT8 and float16 exports expose the same float32 interface.
 */
class AudioClassifier(
    private val interpreter: Interpreter,
    override val modelVersion: String = DEFAULT_MODEL_VERSION,
) : ModalityClassifier {

    override val modality: Modality = Modality.AUDIO

    override fun classify(input: FloatArray): Detection {
        require(input.size == WINDOW_SAMPLES) { "expected $WINDOW_SAMPLES PCM samples" }
        val spectrogram = logMel(input)
        val output = Array(1) { FloatArray(CLASS_COUNT + 1) }
        val elapsedNs = measureNanoTime {
            interpreter.run(spectrogram, output)
        }
        val logits = output[0]
        val probabilities = softmax(logits)
        return Detection(
            modality = modality,
            probabilities = CLASS_LABELS.mapIndexed { i, label ->
                com.humanblackbox.core.ClassProbability(label, probabilities[i])
            },
            unknownProbability = probabilities[CLASS_COUNT],
            latencyMs = elapsedNs / 1_000_000f,
            modelVersion = modelVersion,
            timestampMs = System.currentTimeMillis(),
        )
    }

    /**
     * Real log-mel spectrogram, shared contract with the Python training export.
     *
     * 960 ms at 16 kHz = 15,360 samples, split into 96 contiguous 10 ms frames
     * (160 samples, no overlap). Each frame is Hann-windowed and zero-padded to
     * a 512-point FFT. The power spectrum feeds 64 triangular HTK-mel filters
     * spanning 0..8,000 Hz, and each band is natural-log compressed:
     *
     *     mel[f, m] = ln(max(sum_b filter[m][b] * |X_f[b]|^2 / FFT_SIZE, 1e-8))
     *
     * Output is row-major [FRAME_COUNT, MEL_BINS] = [96, 64], packed as the
     * native-order direct ByteBuffer for the `[1, 96, 64, 1]` input tensor.
     */
    internal fun logMel(pcm: FloatArray): ByteBuffer {
        require(pcm.size == WINDOW_SAMPLES) { "expected $WINDOW_SAMPLES PCM samples" }
        val mel = FloatArray(FRAME_COUNT * MEL_BINS)
        val re = FloatArray(FFT_SIZE)
        val im = FloatArray(FFT_SIZE)
        val power = FloatArray(FFT_SIZE / 2 + 1)
        val hann = HANN_WINDOW
        var cursor = 0
        for (frame in 0 until FRAME_COUNT) {
            val start = frame * FRAME_SAMPLES
            for (i in 0 until FFT_SIZE) {
                re[i] = if (i < FRAME_SAMPLES) pcm[start + i] * hann[i] else 0f
                im[i] = 0f
            }
            fftInPlace(re, im)
            val scale = 1f / FFT_SIZE
            for (b in power.indices) {
                power[b] = (re[b] * re[b] + im[b] * im[b]) * scale
            }
            for (m in 0 until MEL_BINS) {
                val filter = MEL_FILTERS[m]
                var energy = 0f
                for (b in power.indices) energy += filter[b] * power[b]
                mel[cursor++] = kotlin.math.ln(kotlin.math.max(energy, 1e-8f))
            }
        }
        return ByteBuffer.allocateDirect(4 * mel.size)
            .order(ByteOrder.nativeOrder())
            .also { buffer -> mel.forEach(buffer::putFloat) }
            .also { it.rewind() }
    }

    /** Iterative radix-2 Cooley-Tukey FFT; length must be a power of two. */
    private fun fftInPlace(re: FloatArray, im: FloatArray) {
        val n = re.size
        var j = 0
        for (i in 1 until n) {
            var bit = n shr 1
            while (j and bit != 0) {
                j = j xor bit
                bit = bit shr 1
            }
            j = j or bit
            if (i < j) {
                val tr = re[i]; re[i] = re[j]; re[j] = tr
                val ti = im[i]; im[i] = im[j]; im[j] = ti
            }
        }
        var len = 2
        while (len <= n) {
            val angle = -2.0 * kotlin.math.PI / len
            val wRe = kotlin.math.cos(angle)
            val wIm = kotlin.math.sin(angle)
            var i = 0
            while (i < n) {
                var curRe = 1.0
                var curIm = 0.0
                val half = len / 2
                for (k in 0 until half) {
                    val aRe = re[i + k]
                    val aIm = im[i + k]
                    val bRe = re[i + k + half]
                    val bIm = im[i + k + half]
                    val tRe = bRe * curRe - bIm * curIm
                    val tIm = bRe * curIm + bIm * curRe
                    re[i + k] = (aRe + tRe).toFloat()
                    im[i + k] = (aIm + tIm).toFloat()
                    re[i + k + half] = (aRe - tRe).toFloat()
                    im[i + k + half] = (aIm - tIm).toFloat()
                    val nextRe = curRe * wRe - curIm * wIm
                    curIm = curRe * wIm + curIm * wRe
                    curRe = nextRe
                }
                i += len
            }
            len = len shl 1
        }
    }

    private fun softmax(logits: FloatArray): FloatArray {
        val max = logits.maxOrNull() ?: 0f
        val exps = FloatArray(logits.size) { kotlin.math.exp(logits[it] - max) }
        val sum = exps.sum()
        return FloatArray(exps.size) { exps[it] / sum }
    }

    fun close() = interpreter.close()

    companion object {
        const val SAMPLE_RATE_HZ = 16_000
        const val WINDOW_SAMPLES = 15_360 // 960 ms
        const val HOP_SAMPLES = 7_680 // 480 ms
        const val FRAME_COUNT = 96
        const val MEL_BINS = 64
        const val FRAME_SAMPLES = 160 // 10 ms per mel frame
        const val FFT_SIZE = 512

        private val HANN_WINDOW = FloatArray(FRAME_SAMPLES) { i ->
            (0.5 - 0.5 * kotlin.math.cos(2.0 * kotlin.math.PI * i / (FRAME_SAMPLES - 1))).toFloat()
        }

        /** 64 triangular HTK-mel filters over bins 0..FFT_SIZE/2, 0..8 kHz. */
        private val MEL_FILTERS: Array<FloatArray> by lazy {
            val binCount = FFT_SIZE / 2 + 1
            val melMin = 2595.0 * kotlin.math.log10(1.0 + 0.0 / 700.0)
            val melMax = 2595.0 * kotlin.math.log10(1.0 + (SAMPLE_RATE_HZ / 2.0) / 700.0)
            fun melToHz(mel: Double) = 700.0 * (Math.pow(10.0, mel / 2595.0) - 1.0)
            val edges = DoubleArray(MEL_BINS + 2) { i ->
                melToHz(melMin + (melMax - melMin) * i / (MEL_BINS + 1))
            }
            Array(MEL_BINS) { m ->
                FloatArray(binCount) { b ->
                    val freq = b.toDouble() * SAMPLE_RATE_HZ / FFT_SIZE
                    when {
                        freq <= edges[m] || freq >= edges[m + 2] -> 0f
                        freq <= edges[m + 1] ->
                            ((freq - edges[m]) / (edges[m + 1] - edges[m])).toFloat()
                        else ->
                            ((edges[m + 2] - freq) / (edges[m + 2] - edges[m + 1])).toFloat()
                    }
                }
            }
        }
        private const val DEFAULT_MODEL_VERSION = "audio-perch-at-v2-int8"

        /** Loads the optional bundled model; returns null when it is absent or invalid. */
        fun fromAsset(
            context: Context,
            assetPath: String = "models/audio.tflite",
            modelVersion: String? = null,
        ): AudioClassifier? {
            val interpreter = loadInterpreter(context, assetPath) ?: return null
            return AudioClassifier(interpreter, modelVersion ?: DEFAULT_MODEL_VERSION)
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
    }
}
