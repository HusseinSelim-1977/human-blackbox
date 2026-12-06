package com.humanblackbox.app

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.camera.view.PreviewView
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.humanblackbox.core.CouncilMessage
import com.humanblackbox.core.HardwareLink
import com.humanblackbox.core.LinkStatus
import com.humanblackbox.core.RuntimeBackend
import com.humanblackbox.core.RuntimeBenchmark
import com.humanblackbox.core.RuntimeModelState
import com.humanblackbox.core.RuntimeSnapshot

private val Ink = Color(0xFF080A0E)
private val Panel = Color(0xFF11151C)
private val Line = Color(0xFF222A36)
private val Primary = Color(0xFFE9EEF6)
private val Muted = Color(0xFF7F8A9B)
private val Accent = Color(0xFF7AE7C7)
private val Warn = Color(0xFFFFB86B)
private val Danger = Color(0xFFFF6473)

private val LabelStyle = TextStyle(
    fontSize = 10.sp,
    fontWeight = FontWeight.Medium,
    letterSpacing = 1.4.sp,
    color = Muted,
)

/** Live, local-only dashboard. Every value comes from [snapshot]; none is seeded. */
@Composable
fun LiveDashboard(
    snapshot: RuntimeSnapshot,
    checkIn: LocalCheckInState?,
    notice: String?,
    cameraGranted: Boolean,
    micGranted: Boolean,
    onBindPreview: (PreviewView, LifecycleOwner) -> Unit,
    onRequestCamera: () -> Unit,
    onRequestMic: () -> Unit,
    onConfirmCheckIn: () -> Unit,
) {
    val lifecycleOwner = LocalLifecycleOwner.current
    val previewRef = remember { mutableStateOf<PreviewView?>(null) }
    LaunchedEffect(previewRef.value, cameraGranted, micGranted) {
        previewRef.value?.let { onBindPreview(it, lifecycleOwner) }
    }
    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        val loadedModels = snapshot.modelStatuses.count { it.state == RuntimeModelState.LOCAL_MODEL_LOADED }
        Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(
                if (snapshot.backend == RuntimeBackend.LOCAL_MODEL_ASSETS) {
                    "LOCAL MODEL ASSETS · $loadedModels/${snapshot.modelStatuses.size} loaded"
                } else {
                    "LOCAL HEURISTIC FALLBACK"
                },
                style = LabelStyle,
                color = Accent,
                modifier = Modifier.weight(1f),
            )
            StatusPill(snapshot.connection)
        }

        Text(
            modelLoadSummary(snapshot),
            style = LabelStyle.copy(color = Muted),
            modifier = Modifier.fillMaxWidth(),
        )

        Row(modifier = Modifier.fillMaxWidth().height(264.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Box(
                modifier = Modifier.weight(1.15f).clip(RoundedCornerShape(18.dp)).background(Panel)
                    .border(1.dp, Line, RoundedCornerShape(18.dp)),
            ) {
                AndroidView(
                    modifier = Modifier.fillMaxSize(),
                    factory = { context ->
                        PreviewView(context).apply {
                            implementationMode = PreviewView.ImplementationMode.COMPATIBLE
                            scaleType = PreviewView.ScaleType.FILL_CENTER
                        }.also { previewRef.value = it }
                    },
                )
                Column(
                    modifier = Modifier.align(Alignment.BottomStart).padding(10.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    val links = snapshot.adapters
                    AdapterChip("CAM", links.camera)
                    AdapterChip("MIC", links.microphone)
                    AdapterChip("IMU", links.imu)
                    AdapterChip("FUS", links.fusion)
                }
            }
            CouncilPanel(messages = snapshot.council, modifier = Modifier.weight(1f))
        }

        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (!cameraGranted) {
                SmallAction("ENABLE CAMERA", onRequestCamera)
            }
            if (!micGranted) {
                SmallAction("ENABLE MIC", onRequestMic)
            }
        }

        StatusPanel(snapshot = snapshot)

        checkIn?.let { state ->
            Column(modifier = Modifier.fillMaxWidth().panel(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    if (state.escalated) "LOCAL ESCALATION SENT" else "CHECK-IN ${state.secondsLeft}s",
                    style = LabelStyle,
                    color = Danger,
                )
                Text(
                    "Local notification only — no call, SMS, contact or cloud service is used.",
                    color = Muted,
                    fontSize = 12.sp,
                )
                SmallAction("CONFIRM I'M OK", onConfirmCheckIn)
            }
        }
        notice?.let { Text(it, color = Muted, fontSize = 12.sp) }
        Spacer(modifier = Modifier.height(4.dp))
    }
}

@Composable
private fun StatusPill(status: LinkStatus) {
    val online = status == LinkStatus.ONLINE
    val tint = if (online) Accent else if (status == LinkStatus.OFFLINE) Danger else Muted
    Box(
        modifier = Modifier.clip(RoundedCornerShape(999.dp)).background(tint.copy(alpha = 0.12f))
            .border(1.dp, tint.copy(alpha = 0.45f), RoundedCornerShape(999.dp))
            .padding(horizontal = 12.dp, vertical = 6.dp),
    ) {
        Text(status.name, style = LabelStyle, color = tint)
    }
}

@Composable
private fun AdapterChip(label: String, link: HardwareLink) {
    val tint = linkColor(link.status)
    Row(
        modifier = Modifier.clip(RoundedCornerShape(999.dp)).background(Ink.copy(alpha = 0.82f))
            .border(1.dp, tint.copy(alpha = 0.4f), RoundedCornerShape(999.dp))
            .padding(horizontal = 10.dp, vertical = 5.dp)
            .semantics { contentDescription = "$label ${link.status.name}: ${link.detail}" },
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Box(modifier = Modifier.size(6.dp).clip(CircleShape).background(tint))
        Text(label, style = LabelStyle.copy(color = Primary), fontFamily = FontFamily.Monospace)
        Text(
            link.status.name,
            color = tint,
            fontFamily = FontFamily.Monospace,
            fontSize = 10.sp,
        )
    }
}

private fun linkColor(status: LinkStatus): Color = when (status) {
    LinkStatus.ONLINE -> Accent
    LinkStatus.OFFLINE -> Danger
    LinkStatus.UNKNOWN -> Muted
}

@Composable
private fun CouncilPanel(messages: List<CouncilMessage>, modifier: Modifier = Modifier) {
    val latest = messages.takeLast(24).asReversed().distinctBy { it.avatar.ifBlank { it.agent } }
    val agents = listOf("AUD", "MOT", "VIS", "FUS")
    Column(modifier = modifier.panel(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("COUNCIL", style = LabelStyle, color = Accent)
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            agents.forEachIndexed { index, tag ->
                val message = latest.firstOrNull {
                    it.avatar.equals(tag, ignoreCase = true) || it.agent.contains(tag, ignoreCase = true)
                }
                BotAvatar(tag = tag, index = index, active = message != null)
            }
        }
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (latest.isEmpty()) {
                Text("Council silent. Waiting for local adapter evidence…", color = Muted, fontSize = 12.sp)
            } else {
                latest.take(4).forEach { message ->
                    Text(message.avatar.ifBlank { message.agent }, style = LabelStyle, color = Accent)
                    Text(
                        message.text,
                        color = Primary,
                        fontSize = 12.sp,
                        maxLines = 3,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

@Composable
private fun BotAvatar(tag: String, index: Int, active: Boolean) {
    val transition = rememberInfiniteTransition(label = "council-$tag")
    val pulse by transition.animateFloat(
        initialValue = 0.94f,
        targetValue = 1.06f,
        animationSpec = infiniteRepeatable(
            tween(1_100 + index * 180, easing = FastOutSlowInEasing),
            RepeatMode.Reverse,
        ),
        label = "pulse-$tag",
    )
    val tilt by transition.animateFloat(
        initialValue = -4f,
        targetValue = 4f,
        animationSpec = infiniteRepeatable(
            tween(1_700 + index * 210, easing = FastOutSlowInEasing),
            RepeatMode.Reverse,
        ),
        label = "tilt-$tag",
    )
    Box(
        modifier = Modifier.size(40.dp).graphicsLayer { scaleX = pulse; scaleY = pulse; rotationZ = tilt }
            .clip(CircleShape)
            .background(if (active) Accent.copy(alpha = 0.18f) else Panel)
            .border(1.dp, if (active) Accent.copy(alpha = 0.6f) else Line, CircleShape)
            .semantics { contentDescription = "$tag council bot" },
        contentAlignment = Alignment.Center,
    ) {
        Text(tag, color = if (active) Accent else Muted, fontFamily = FontFamily.Monospace, fontSize = 10.sp)
    }
}

@Composable
private fun StatusPanel(snapshot: RuntimeSnapshot) {
    Column(modifier = Modifier.fillMaxWidth().panel(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("BENCHMARK · Z-SCORE", style = LabelStyle, color = Accent)
        Text(
            if (snapshot.backend == RuntimeBackend.LOCAL_MODEL_ASSETS) {
                "Backend: ${snapshot.backend.name}. Interpreters are bound but no tensor input is supplied; " +
                    "timings below are local rule timings, not model inference."
            } else {
                "Backend: ${snapshot.backend.name}. No trained model loaded; timings below are " +
                    "wall-clock rule timings, not model inference."
            },
            color = Muted,
            fontSize = 11.sp,
        )
        if (snapshot.benchmarks.isEmpty()) {
            Text("No local benchmark samples yet.", color = Muted, fontSize = 12.sp)
        } else {
            snapshot.benchmarks.forEach { BenchmarkRow(it) }
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            val measured = snapshot.benchmarks.any { it.meanMs > 0.0 }
            MetricTile("THINK ms", formatTiming(snapshot.thinkMs, measured), Modifier.weight(1f))
            MetricTile("RESPOND ms", formatTiming(snapshot.respondMs, measured), Modifier.weight(1f))
        }
        Text("DECISION", style = LabelStyle)
        Text(
            snapshot.decisionText.ifBlank { "Awaiting local decision…" },
            color = Primary,
            fontSize = 13.sp,
        )
        Text("RESPONSE", style = LabelStyle)
        Text(
            snapshot.responseText.ifBlank { "No response produced yet." },
            color = Primary,
            fontSize = 13.sp,
        )
        Text("LOCAL THOUGHTS · RULE STEPS", style = LabelStyle)
        if (snapshot.thoughts.isEmpty()) {
            Text(
                "No rule steps yet. Waiting for local adapter evidence…",
                color = Muted,
                fontSize = 12.sp,
            )
        } else {
            snapshot.thoughts.takeLast(4).asReversed().forEach { thought ->
                Text(
                    "${thought.model} · rule weight ${formatWeight(thought.confidence)} " +
                        "(not a calibrated probability) · ${thought.latencyMs} ms rule time",
                    color = Muted,
                    fontSize = 11.sp,
                )
                Text(thought.text, color = Primary, fontSize = 12.sp)
            }
        }
    }
}

@Composable
private fun BenchmarkRow(row: RuntimeBenchmark) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(row.model, color = Primary, fontSize = 12.sp, modifier = Modifier.weight(1.2f))
        Text(formatMetric(row.meanMs), color = Muted, fontFamily = FontFamily.Monospace, fontSize = 11.sp)
        Text(formatMetric(row.p95Ms), color = Muted, fontFamily = FontFamily.Monospace, fontSize = 11.sp)
        Text(
            formatScore(row.zScore),
            color = if (kotlin.math.abs(row.zScore) > 2.0 && row.zScore.isFinite()) Warn else Accent,
            fontFamily = FontFamily.Monospace,
            fontSize = 11.sp,
        )
        Text(
            row.status.ifBlank { "TBD" },
            color = Muted,
            fontFamily = FontFamily.Monospace,
            fontSize = 10.sp,
            modifier = Modifier.width(58.dp),
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun MetricTile(label: String, value: String, modifier: Modifier = Modifier) {
    Column(modifier = modifier.clip(RoundedCornerShape(12.dp)).background(Ink).padding(12.dp)) {
        Text(label, style = LabelStyle)
        Text(value, color = Primary, fontFamily = FontFamily.Monospace, fontSize = 16.sp)
    }
}

@Composable
private fun SmallAction(label: String, onClick: () -> Unit) {
    Button(
        onClick = onClick,
        modifier = Modifier.heightIn(min = 44.dp).semantics { contentDescription = label },
        colors = ButtonDefaults.buttonColors(containerColor = Line, contentColor = Primary),
    ) {
        Text(label, style = LabelStyle.copy(color = Primary))
    }
}

private fun Modifier.panel(): Modifier = this.clip(RoundedCornerShape(16.dp))
    .background(Panel)
    .border(1.dp, Line, RoundedCornerShape(16.dp))
    .padding(14.dp)

/** Load-state summary only; never an inference result or an accuracy claim. */
private fun modelLoadSummary(snapshot: RuntimeSnapshot): String {
    if (snapshot.modelStatuses.isEmpty()) {
        return "MODEL LOAD: UNKNOWN — no per-modality load report supplied"
    }
    return "MODEL LOAD: " + snapshot.modelStatuses.joinToString(" · ") {
        "${it.modality.name}=${it.state.name}"
    }
}

private fun formatWeight(weight: Float): String =
    if (!weight.isFinite()) "TBD" else "%.2f".format(weight)

private fun formatTiming(ms: Long, measured: Boolean): String = when {
    ms > 0L -> "$ms ms"
    measured -> "<1 ms"
    else -> "MEASURING"
}

private fun formatMetric(ms: Double): String =
    if (!ms.isFinite() || ms <= 0.0) "MEASURING" else "%.1f".format(ms)

private fun formatScore(score: Double): String =
    if (!score.isFinite() || score == 0.0) "TBD" else if (score > 0) "+%.2f".format(score) else "%.2f".format(score)
