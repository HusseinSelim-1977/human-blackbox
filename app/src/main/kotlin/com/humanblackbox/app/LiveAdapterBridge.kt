package com.humanblackbox.app

import androidx.camera.view.PreviewView
import androidx.lifecycle.LifecycleOwner
import com.humanblackbox.core.LinkStatus
import com.humanblackbox.core.LocalModelRuntime
import com.humanblackbox.sensors.LiveHardwareAdapters
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch

/**
 * Wires the real hardware adapters into the local runtime. Only adapter state
 * and normalized levels are forwarded; no synthetic sensor value is produced.
 */
internal class LiveAdapterBridge(
    private val adapters: LiveHardwareAdapters,
    private val runtime: LocalModelRuntime,
) {
    fun bindCamera(view: PreviewView, lifecycleOwner: LifecycleOwner) {
        adapters.bindCameraPreview(view, lifecycleOwner)
    }

    suspend fun start() = coroutineScope {
        adapters.start()
        launch {
            adapters.statuses.collect { status ->
                runtime.onAdapterStatuses(status)
                runtime.onCameraFrame(status.camera.status == LinkStatus.ONLINE)
            }
        }
        launch {
            adapters.audioLevels.collect { runtime.onAudioLevel(it) }
        }
        launch {
            adapters.imuMotion.collect { runtime.onImuMotion(it) }
        }
    }

    fun stop() = adapters.stop()
}
