package com.humanblackbox.sensors

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import androidx.camera.core.CameraSelector
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import com.humanblackbox.core.AdapterStatus
import com.humanblackbox.core.HardwareLink
import com.humanblackbox.core.LinkStatus
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.util.concurrent.Executor
import kotlin.math.hypot

/** Live, in-memory hardware streams for the frontend. No raw payload is stored. */
interface LiveHardwareAdapters {
    /** 320x320 ARGB analyzer frames, emitted only while a bound preview is live. */
    val cameraFrames: Flow<IntArray>

    /** Normalized microphone RMS in 0..1, computed from each read chunk. */
    val audioLevels: Flow<Float>

    /** Normalized IMU motion in 0..1, computed from real accelerometer/gyro events. */
    val imuMotion: Flow<Float>

    /** Live link state for camera, microphone, IMU and their fusion. */
    val statuses: Flow<AdapterStatus>

    /** Binds the camera preview and analysis use cases to a UI lifecycle. */
    fun bindCameraPreview(view: PreviewView, lifecycleOwner: LifecycleOwner)

    fun start()

    fun stop()
}

fun createLiveHardwareAdapters(context: Context): LiveHardwareAdapters =
    DefaultLiveHardwareAdapters(context.applicationContext)

private enum class LinkKey { CAMERA, MICROPHONE, IMU }

private class DefaultLiveHardwareAdapters(
    private val context: Context,
) : LiveHardwareAdapters {
    private val mainExecutor: Executor = ContextCompat.getMainExecutor(context)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val cameraSource = CameraXVisionSource()

    private val cameraFramesFlow = MutableSharedFlow<IntArray>(
        extraBufferCapacity = 1,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    private val audioLevelsFlow = MutableSharedFlow<Float>(
        extraBufferCapacity = 1,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    private val imuMotionFlow = MutableSharedFlow<Float>(
        extraBufferCapacity = 1,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    private val statusFlow = MutableStateFlow(
        AdapterStatus(
            camera = offlineLink("camera", "stopped"),
            microphone = offlineLink("microphone", "stopped"),
            imu = offlineLink("imu", "stopped"),
            fusion = offlineLink("fusion", "stopped"),
        ),
    )

    override val cameraFrames: Flow<IntArray> get() = cameraFramesFlow
    override val audioLevels: Flow<Float> get() = audioLevelsFlow
    override val imuMotion: Flow<Float> get() = imuMotionFlow
    override val statuses: Flow<AdapterStatus> get() = statusFlow.asStateFlow()

    private var running = false
    private var generation = 0
    private var cameraProvider: ProcessCameraProvider? = null
    private var previewView: PreviewView? = null
    private var lifecycleOwner: LifecycleOwner? = null
    private var cameraJob: kotlinx.coroutines.Job? = null
    private var audioJob: kotlinx.coroutines.Job? = null
    private var imuJob: kotlinx.coroutines.Job? = null

    override fun bindCameraPreview(view: PreviewView, lifecycleOwner: LifecycleOwner) {
        if (!hasPermission(Manifest.permission.CAMERA)) {
            updateLink(LinkKey.CAMERA, LinkStatus.OFFLINE, "permission denied")
            return
        }
        this.previewView = view
        this.lifecycleOwner = lifecycleOwner
        if (running) refreshCameraBinding()
    }

    override fun start() {
        if (running) return
        running = true
        generation++
        startCamera()
        startAudio()
        startImu()
    }

    override fun stop() {
        if (!running && cameraProvider == null) return
        running = false
        generation++
        cameraSource.enable(false)
        cameraJob?.cancel()
        audioJob?.cancel()
        imuJob?.cancel()
        cameraJob = null
        audioJob = null
        imuJob = null
        val provider = cameraProvider
        cameraProvider = null
        previewView = null
        lifecycleOwner = null
        mainExecutor.execute {
            runCatching { provider?.unbindAll() }
        }
        statusFlow.value = AdapterStatus(
            camera = offlineLink("camera", "stopped"),
            microphone = offlineLink("microphone", "stopped"),
            imu = offlineLink("imu", "stopped"),
            fusion = offlineLink("fusion", "stopped"),
        )
    }

    private fun hasPermission(permission: String): Boolean =
        ContextCompat.checkSelfPermission(context, permission) ==
            PackageManager.PERMISSION_GRANTED

    private fun startCamera() {
        if (!hasPermission(Manifest.permission.CAMERA)) {
            updateLink(LinkKey.CAMERA, LinkStatus.OFFLINE, "permission denied")
            return
        }
        if (!context.packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            updateLink(LinkKey.CAMERA, LinkStatus.OFFLINE, "no camera")
            return
        }
        if (cameraJob == null) {
            cameraJob = scope.launch {
                cameraSource.frames.collect { frame -> cameraFramesFlow.tryEmit(frame.argb) }
            }
        }
        val token = generation
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener(
            {
                if (token != generation || !running) return@addListener
                val provider = try {
                    future.get()
                } catch (e: Exception) {
                    updateLink(LinkKey.CAMERA, LinkStatus.OFFLINE, "camera unavailable")
                    return@addListener
                }
                cameraProvider = provider
                refreshCameraBinding()
            },
            mainExecutor,
        )
    }

    private fun refreshCameraBinding() {
        val provider = cameraProvider ?: return
        val view = previewView
        val owner = lifecycleOwner
        if (view == null || owner == null) {
            updateLink(LinkKey.CAMERA, LinkStatus.OFFLINE, "preview not bound")
            return
        }
        val targetView = view
        val targetOwner = owner
        val token = generation
        targetView.post {
            if (token != generation || !running ||
                previewView !== targetView || lifecycleOwner !== targetOwner
            ) {
                return@post
            }
            if (!hasPermission(Manifest.permission.CAMERA)) {
                updateLink(LinkKey.CAMERA, LinkStatus.OFFLINE, "permission denied")
                return@post
            }
            try {
                provider.unbindAll()
                val preview = Preview.Builder().build().also {
                    it.setSurfaceProvider(targetView.surfaceProvider)
                }
                val analysis = cameraSource.createImageAnalysis(mainExecutor)
                provider.bindToLifecycle(
                    targetOwner,
                    CameraSelector.DEFAULT_BACK_CAMERA,
                    preview,
                    analysis,
                )
                cameraSource.enable(true)
                updateLink(LinkKey.CAMERA, LinkStatus.ONLINE, "camera live")
            } catch (e: Exception) {
                cameraSource.enable(false)
                updateLink(LinkKey.CAMERA, LinkStatus.OFFLINE, "camera bind failed")
            }
        }
    }

    private fun startAudio() {
        if (!hasPermission(Manifest.permission.RECORD_AUDIO)) {
            updateLink(LinkKey.MICROPHONE, LinkStatus.OFFLINE, "permission denied")
            return
        }
        audioJob = scope.launch {
            audioLevelFlow().collect { level -> audioLevelsFlow.tryEmit(level) }
        }
    }

    private fun audioLevelFlow(): Flow<Float> = callbackFlow {
        if (!hasPermission(Manifest.permission.RECORD_AUDIO)) {
            updateLink(LinkKey.MICROPHONE, LinkStatus.OFFLINE, "permission denied")
            close()
            return@callbackFlow
        }
        val minBuffer = AudioRecord.getMinBufferSize(
            AudioContracts.SAMPLE_RATE_HZ,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        if (minBuffer <= 0) {
            updateLink(LinkKey.MICROPHONE, LinkStatus.OFFLINE, "audio input unavailable")
            close()
            return@callbackFlow
        }
        val samples = ShortArray(maxOf(minBuffer / 2, 1_024))
        var record: AudioRecord? = null
        try {
            record = AudioRecord(
                MediaRecorder.AudioSource.MIC,
                AudioContracts.SAMPLE_RATE_HZ,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                maxOf(minBuffer, samples.size * 2),
            )
            if (record.state != AudioRecord.STATE_INITIALIZED) {
                updateLink(LinkKey.MICROPHONE, LinkStatus.OFFLINE, "microphone unavailable")
                close()
                return@callbackFlow
            }
            record.startRecording()
            updateLink(LinkKey.MICROPHONE, LinkStatus.ONLINE, "microphone live")
            while (isActive) {
                val read = record.read(samples, 0, samples.size)
                if (read < 0) {
                    updateLink(LinkKey.MICROPHONE, LinkStatus.OFFLINE, "audio input error")
                    break
                }
                if (read == 0) continue
                var sumSquares = 0.0
                for (index in 0 until read) {
                    val sample = samples[index] / 32_768f
                    sumSquares += (sample * sample).toDouble()
                }
                val rms = kotlin.math.sqrt(sumSquares / read)
                trySend(rms.coerceIn(0f, 1f))
            }
        } catch (e: SecurityException) {
            updateLink(LinkKey.MICROPHONE, LinkStatus.OFFLINE, "permission denied")
        } catch (e: Exception) {
            updateLink(LinkKey.MICROPHONE, LinkStatus.OFFLINE, "microphone unavailable")
        } finally {
            val active = record
            if (active != null) {
                runCatching {
                    if (active.state == AudioRecord.STATE_INITIALIZED) active.stop()
                }
                active.release()
            }
        }
        awaitClose { }
    }

    private fun startImu() {
        val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as? SensorManager
        val accelerometer = sensorManager?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
        if (sensorManager == null || accelerometer == null) {
            updateLink(LinkKey.IMU, LinkStatus.OFFLINE, "no accelerometer")
            return
        }
        // Android has no runtime permission for accelerometer/gyroscope; availability
        // is checked through SensorManager rather than ContextCompat.
        val gyroscope = sensorManager.getDefaultSensor(Sensor.TYPE_GYROSCOPE)
        imuJob = scope.launch {
            imuMotionFlow(sensorManager, accelerometer, gyroscope).collect { motion ->
                imuMotionFlow.tryEmit(motion)
            }
        }
    }

    private fun imuMotionFlow(
        sensorManager: SensorManager,
        accelerometer: Sensor,
        gyroscope: Sensor?,
    ): Flow<Float> = callbackFlow {
        val handler = Handler(Looper.getMainLooper())
        var gravityX = 0f
        var gravityY = 0f
        var gravityZ = 0f
        var gyroX = 0f
        var gyroY = 0f
        var gyroZ = 0f
        var hasGyro = false

        val listener = object : SensorEventListener {
            override fun onSensorChanged(event: SensorEvent) {
                when (event.sensor.type) {
                    Sensor.TYPE_GYROSCOPE -> {
                        gyroX = event.values[0]
                        gyroY = event.values[1]
                        gyroZ = event.values[2]
                        hasGyro = true
                    }
                    Sensor.TYPE_ACCELEROMETER -> {
                        gravityX = GRAVITY_ALPHA * gravityX + (1f - GRAVITY_ALPHA) * event.values[0]
                        gravityY = GRAVITY_ALPHA * gravityY + (1f - GRAVITY_ALPHA) * event.values[1]
                        gravityZ = GRAVITY_ALPHA * gravityZ + (1f - GRAVITY_ALPHA) * event.values[2]
                        val linear = hypot(
                            hypot(event.values[0] - gravityX, event.values[1] - gravityY),
                            event.values[2] - gravityZ,
                        )
                        val gyro = if (hasGyro) hypot(hypot(gyroX, gyroY), gyroZ) else 0f
                        val level = maxOf(
                            (linear / (2f * 9.81f)).coerceIn(0f, 1f),
                            (gyro / 4f).coerceIn(0f, 1f),
                        )
                        trySend(level)
                    }
                    else -> Unit
                }
            }

            override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
        }

        try {
            sensorManager.registerListener(listener, accelerometer, IMU_PERIOD_US, handler)
            gyroscope?.let { sensorManager.registerListener(listener, it, IMU_PERIOD_US, handler) }
            updateLink(
                LinkKey.IMU,
                LinkStatus.ONLINE,
                if (gyroscope != null) "accelerometer + gyroscope" else "accelerometer",
            )
        } catch (e: SecurityException) {
            updateLink(LinkKey.IMU, LinkStatus.OFFLINE, "sensor access denied")
        }
        awaitClose { sensorManager.unregisterListener(listener) }
    }

    private fun updateLink(key: LinkKey, status: LinkStatus, detail: String) {
        statusFlow.update { current ->
            val updated = when (key) {
                LinkKey.CAMERA -> current.copy(camera = HardwareLink("camera", status, detail))
                LinkKey.MICROPHONE -> current.copy(
                    microphone = HardwareLink("microphone", status, detail),
                )
                LinkKey.IMU -> current.copy(imu = HardwareLink("imu", status, detail))
            }
            val down = listOf(updated.camera, updated.microphone, updated.imu)
                .filter { it.status != LinkStatus.ONLINE }
            val fusion = if (down.isEmpty()) {
                HardwareLink("fusion", LinkStatus.ONLINE, "all adapters live")
            } else {
                HardwareLink(
                    "fusion",
                    LinkStatus.OFFLINE,
                    down.joinToString(",") { it.name },
                )
            }
            updated.copy(fusion = fusion)
        }
    }

    private companion object {
        const val GRAVITY_ALPHA = 0.8f
        const val IMU_PERIOD_US = 10_000

        fun offlineLink(name: String, detail: String) =
            HardwareLink(name, LinkStatus.OFFLINE, detail)
    }
}
