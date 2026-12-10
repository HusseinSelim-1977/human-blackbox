package com.humanblackbox.app

import com.humanblackbox.core.EventType
import java.nio.charset.StandardCharsets
import java.security.MessageDigest

/**
 * One outbound alert. Everything in this file is pure Kotlin (no Android imports) so the
 * failover chain can be exercised on a plain JVM with injected channels.
 *
 * [eventId] and [dispatchEpochSeconds] are the only inputs to the idempotency key. They are
 * captured once at dispatch time, so a retry or a replayed queue entry produces the same key
 * and can never reach a second channel.
 */
data class OutboundAlert(
    val eventId: String,
    val eventType: EventType,
    val dispatchEpochSeconds: Long,
    val summary: String,
    val evidenceRelativePath: String? = null,
) {
    init {
        require(eventId.isNotBlank()) { "eventId must not be blank" }
        require(dispatchEpochSeconds > 0L) { "dispatchEpochSeconds must be positive" }
    }

    /** Stable SHA-256 idempotency key; identical for every retry of this alert. */
    val idempotencyKey: String
        get() = alertIdempotencyKey(eventId, dispatchEpochSeconds)
}

/** Ordered failover chain. ENCRYPTED_QUEUE is the terminal sink, never a delivery. */
enum class AlertChannelKind { FCM, SMS, BLE, ENCRYPTED_QUEUE }

/** Result reported by a single channel attempt. */
sealed interface ChannelResult {
    /** The channel accepted the alert; the chain stops here. */
    data class Delivered(val detail: String = "") : ChannelResult

    /** Transient or channel-level failure; the chain may retry, then advance. */
    data class Failed(val reason: String) : ChannelResult

    /** Channel cannot be used on this device/config; no retry, advance immediately. */
    object Unavailable : ChannelResult
}

/** Final outcome of [AlertFallback.dispatch]. */
enum class AlertDispatchStatus { DELIVERED, QUEUED }

data class AlertDispatchResult(
    val idempotencyKey: String,
    val status: AlertDispatchStatus,
    /** Non-null only for [AlertDispatchStatus.DELIVERED]. */
    val deliveredVia: AlertChannelKind?,
    val attemptedChannels: List<AlertChannelKind>,
    /** Total deliver() invocations across the chain, including bounded retries. */
    val deliveryAttempts: Int,
    /** True when this alert had already been dispatched earlier and no channel was called. */
    val deduplicated: Boolean,
)

/** A delivery mechanism. Implementations live outside this file and may touch Android APIs. */
interface AlertChannel {
    val kind: AlertChannelKind
    fun deliver(alert: OutboundAlert): ChannelResult
}

/**
 * Durable dedup record keyed by [OutboundAlert.idempotencyKey].
 * Production store must be durable/encrypted and keyed by the same idempotency key value.
 */
interface AlertIdempotencyStore {
    fun get(key: String): AlertDispatchResult?
    fun put(key: String, result: AlertDispatchResult)
}

/** Process-local default; not restart-safe. Production store must be durable/encrypted. */
class InMemoryAlertIdempotencyStore : AlertIdempotencyStore {
    private val lock = Any()
    private val entries = mutableMapOf<String, AlertDispatchResult>()
    override fun get(key: String): AlertDispatchResult? = synchronized(lock) { entries[key] }
    override fun put(key: String, result: AlertDispatchResult) {
        synchronized(lock) { entries[key] = result }
    }
}

/**
 * Ordered failover: FCM, then SMS, then BLE, then the encrypted local queue.
 *
 * Guarantees:
 *  - at most one successful channel per alert;
 *  - at most one dispatch per idempotency key (replays return the recorded result);
 *  - each channel is tried at most [maxAttemptsPerChannel] times before advancing;
 *  - if every channel fails, the alert is reported QUEUED. When a queue channel is supplied
 *    it is invoked exactly once as the durable sink; otherwise the caller owns the queue.
 *
 * The queue channel is expected to encrypt on write (see the evidence queue implementation);
 * this class never persists plaintext. Deduplication is delegated to [store] (default
 * in-memory, per-process); a production store must be durable/encrypted and keyed by the same
 * idempotency key so restarts cannot re-dispatch.
 */
class AlertFallback(
    channels: List<AlertChannel>,
    private val maxAttemptsPerChannel: Int = 2,
    private val store: AlertIdempotencyStore = InMemoryAlertIdempotencyStore(),
) {
    private val orderedChannels: List<AlertChannel> = channels.toList()
    private val lock = Any()

    init {
        require(orderedChannels.isNotEmpty()) { "at least one alert channel is required" }
        require(maxAttemptsPerChannel >= 1) { "maxAttemptsPerChannel must be >= 1" }
        val kinds = orderedChannels.map { it.kind }
        require(kinds.size == kinds.distinct().size) { "duplicate alert channel kinds: $kinds" }
        val queueIndex = kinds.indexOf(AlertChannelKind.ENCRYPTED_QUEUE)
        require(queueIndex == -1 || queueIndex == kinds.lastIndex) {
            "the encrypted queue must be the last channel in the chain"
        }
    }

    fun dispatch(alert: OutboundAlert): AlertDispatchResult {
        val key = alert.idempotencyKey
        synchronized(lock) {
            val previous = store.get(key)
            if (previous != null) return previous.copy(deduplicated = true)
            val result = runChain(alert, key)
            store.put(key, result)
            return result
        }
    }

    private fun runChain(alert: OutboundAlert, key: String): AlertDispatchResult {
        val attempted = mutableListOf<AlertChannelKind>()
        var calls = 0
        for (channel in orderedChannels) {
            attempted += channel.kind
            if (channel.kind == AlertChannelKind.ENCRYPTED_QUEUE) {
                // Terminal sink: a queue write is not a delivery, and its outcome does not
                // change the reported status. Callers treat QUEUED as "local custody only".
                runCatching { channel.deliver(alert) }
                calls++
                return AlertDispatchResult(
                    idempotencyKey = key,
                    status = AlertDispatchStatus.QUEUED,
                    deliveredVia = null,
                    attemptedChannels = attempted.toList(),
                    deliveryAttempts = calls,
                    deduplicated = false,
                )
            }
            val attempt = attempt(channel, alert)
            calls += attempt.calls
            if (attempt.delivered) {
                return AlertDispatchResult(
                    idempotencyKey = key,
                    status = AlertDispatchStatus.DELIVERED,
                    deliveredVia = channel.kind,
                    attemptedChannels = attempted.toList(),
                    deliveryAttempts = calls,
                    deduplicated = false,
                )
            }
        }
        return AlertDispatchResult(
            idempotencyKey = key,
            status = AlertDispatchStatus.QUEUED,
            deliveredVia = null,
            attemptedChannels = attempted.toList(),
            deliveryAttempts = calls,
            deduplicated = false,
        )
    }

    private fun attempt(channel: AlertChannel, alert: OutboundAlert): ChannelAttempt {
        var calls = 0
        repeat(maxAttemptsPerChannel) {
            calls++
            val result = runCatching { channel.deliver(alert) }
                .getOrElse { throwable ->
                    ChannelResult.Failed(throwable.message ?: throwable::class.java.simpleName)
                }
            when (result) {
                is ChannelResult.Delivered -> return ChannelAttempt(delivered = true, calls = calls)
                // No retry when the channel is structurally unavailable.
                ChannelResult.Unavailable -> return ChannelAttempt(delivered = false, calls = calls)
                is ChannelResult.Failed -> Unit
            }
        }
        return ChannelAttempt(delivered = false, calls = calls)
    }

    private data class ChannelAttempt(val delivered: Boolean, val calls: Int)
}

/**
 * SHA-256 of `"<eventId>|<dispatchEpochSeconds>"` as lowercase hex.
 *
 * Deliberately excludes attempts, channel and payload so the key is stable across retries and
 * process restarts. It leaks no personal data beyond the event ID the caller already owns.
 */
fun alertIdempotencyKey(eventId: String, dispatchEpochSeconds: Long): String {
    val digest = MessageDigest.getInstance("SHA-256")
        .digest("$eventId|$dispatchEpochSeconds".toByteArray(StandardCharsets.UTF_8))
    val hex = StringBuilder(digest.size * 2)
    for (byte in digest) {
        val value = byte.toInt() and 0xff
        hex.append(HEX_DIGITS[value ushr 4]).append(HEX_DIGITS[value and 0x0f])
    }
    return hex.toString()
}

private const val HEX_DIGITS = "0123456789abcdef"
