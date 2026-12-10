package com.humanblackbox.app

import com.humanblackbox.core.EventType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * JVM tests for the alert failover chain. Channels are injected fakes so no Android API,
 * Firebase, SMS or BLE stack is involved.
 */
class AlertFallbackTest {
    private val alert = OutboundAlert(
        eventId = "evt-1",
        eventType = EventType.FALL,
        dispatchEpochSeconds = 1_000L,
        summary = "test alert",
    )

    @Test
    fun fcmSuccessDoesNotCallLaterChannels() {
        val fcm = FakeChannel(AlertChannelKind.FCM)
        val sms = FakeChannel(AlertChannelKind.SMS)
        val ble = FakeChannel(AlertChannelKind.BLE)
        val queue = FakeChannel(AlertChannelKind.ENCRYPTED_QUEUE)

        val result = AlertFallback(listOf(fcm, sms, ble, queue)).dispatch(alert)

        assertEquals(AlertDispatchStatus.DELIVERED, result.status)
        assertEquals(AlertChannelKind.FCM, result.deliveredVia)
        assertEquals(1, fcm.calls)
        assertEquals(0, sms.calls)
        assertEquals(0, ble.calls)
        assertEquals(0, queue.calls)
    }

    @Test
    fun fcmFailureFallsOverToSms() {
        val fcm = FakeChannel(AlertChannelKind.FCM, ChannelResult.Failed("no token"))
        val sms = FakeChannel(AlertChannelKind.SMS)
        val ble = FakeChannel(AlertChannelKind.BLE)

        val result = AlertFallback(listOf(fcm, sms, ble)).dispatch(alert)

        assertEquals(AlertDispatchStatus.DELIVERED, result.status)
        assertEquals(AlertChannelKind.SMS, result.deliveredVia)
        assertEquals(listOf(AlertChannelKind.FCM, AlertChannelKind.SMS), result.attemptedChannels)
        assertEquals(1, sms.calls)
        assertEquals(0, ble.calls)
    }

    @Test
    fun fcmAndSmsFailureFallOverToBle() {
        val fcm = FakeChannel(AlertChannelKind.FCM, ChannelResult.Unavailable)
        val sms = FakeChannel(AlertChannelKind.SMS, ChannelResult.Failed("no sim"))
        val ble = FakeChannel(AlertChannelKind.BLE)

        val result = AlertFallback(listOf(fcm, sms, ble)).dispatch(alert)

        assertEquals(AlertDispatchStatus.DELIVERED, result.status)
        assertEquals(AlertChannelKind.BLE, result.deliveredVia)
        assertEquals(1, ble.calls)
    }

    @Test
    fun allChannelsFailQueuesIntoTheEncryptedQueue() {
        val fcm = FakeChannel(AlertChannelKind.FCM, ChannelResult.Failed("no token"))
        val sms = FakeChannel(AlertChannelKind.SMS, ChannelResult.Failed("no sim"))
        val ble = FakeChannel(AlertChannelKind.BLE, ChannelResult.Failed("no peer"))
        val queue = FakeChannel(AlertChannelKind.ENCRYPTED_QUEUE)

        val result = AlertFallback(listOf(fcm, sms, ble, queue)).dispatch(alert)

        assertEquals(AlertDispatchStatus.QUEUED, result.status)
        assertNull(result.deliveredVia)
        assertEquals(1, queue.calls)
        assertEquals(
            listOf(AlertChannelKind.FCM, AlertChannelKind.SMS, AlertChannelKind.BLE, AlertChannelKind.ENCRYPTED_QUEUE),
            result.attemptedChannels,
        )
    }

    @Test
    fun allChannelsFailWithoutQueueChannelStillReportsQueued() {
        val fcm = FakeChannel(AlertChannelKind.FCM, ChannelResult.Failed("no token"))
        val sms = FakeChannel(AlertChannelKind.SMS, ChannelResult.Failed("no sim"))

        val result = AlertFallback(listOf(fcm, sms)).dispatch(alert)

        assertEquals(AlertDispatchStatus.QUEUED, result.status)
        assertNull(result.deliveredVia)
    }

    @Test
    fun replayingTheSameAlertIsDeduplicated() {
        val fcm = FakeChannel(AlertChannelKind.FCM)
        val sms = FakeChannel(AlertChannelKind.SMS)
        val fallback = AlertFallback(listOf(fcm, sms))

        val first = fallback.dispatch(alert)
        val replay = fallback.dispatch(alert.copy(summary = "replayed"))
        val rebuilt = fallback.dispatch(OutboundAlert("evt-1", EventType.FALL, 1_000L, "same key"))

        assertFalse(first.deduplicated)
        assertTrue(replay.deduplicated)
        assertTrue(rebuilt.deduplicated)
        assertEquals(AlertChannelKind.FCM, replay.deliveredVia)
        assertEquals(1, fcm.calls)
        assertEquals(0, sms.calls)
    }

    @Test
    fun idempotencyKeyIsStableLowercaseSha256Hex() {
        val key = alert.idempotencyKey

        assertEquals(alertIdempotencyKey("evt-1", 1_000L), key)
        assertEquals(
            "fe36d462eef221f74add0aa7af1ef61e715000760a338589145b268a53e43281",
            key,
        )
        assertTrue(key.matches(Regex("[0-9a-f]{64}")))
        assertEquals(
            "055cd6cddd50226ddd822047ccdb7f362925be190628fe65bb1bbe2797bb9f6d",
            alertIdempotencyKey("evt-2", 1_000L),
        )
        assertTrue(alertIdempotencyKey("evt-1", 1_001L) != key)
    }

    @Test
    fun retriesAreBoundedPerChannel() {
        val fcm = FakeChannel(AlertChannelKind.FCM, ChannelResult.Failed("no token"))
        val sms = FakeChannel(AlertChannelKind.SMS)

        val result = AlertFallback(listOf(fcm, sms), maxAttemptsPerChannel = 2).dispatch(alert)

        assertEquals(AlertChannelKind.SMS, result.deliveredVia)
        assertEquals(2, fcm.calls)
        assertEquals(3, result.deliveryAttempts)
    }

    @Test
    fun restartWithSharedStoreDedupesWithoutReDispatch() {
        val sharedStore = InMemoryAlertIdempotencyStore()
        val firstFcm = FakeChannel(AlertChannelKind.FCM)
        val first = AlertFallback(listOf(firstFcm), store = sharedStore).dispatch(alert)

        val restartedFcm = FakeChannel(AlertChannelKind.FCM)
        val restartedSms = FakeChannel(AlertChannelKind.SMS)
        val replay = AlertFallback(listOf(restartedFcm, restartedSms), store = sharedStore).dispatch(alert)

        assertFalse(first.deduplicated)
        assertEquals(AlertDispatchStatus.DELIVERED, replay.status)
        assertTrue(replay.deduplicated)
        assertEquals(AlertChannelKind.FCM, replay.deliveredVia)
        assertEquals(1, firstFcm.calls)
        assertEquals(0, restartedFcm.calls)
        assertEquals(0, restartedSms.calls)
    }

    @Test
    fun emptySharedStoreDispatchesNormally() {
        val sharedStore = InMemoryAlertIdempotencyStore()
        val fcm = FakeChannel(AlertChannelKind.FCM)

        val result = AlertFallback(listOf(fcm), store = sharedStore).dispatch(alert)

        assertEquals(AlertDispatchStatus.DELIVERED, result.status)
        assertEquals(AlertChannelKind.FCM, result.deliveredVia)
        assertFalse(result.deduplicated)
        assertEquals(1, fcm.calls)
    }

    @Test
    fun persistedQueuedResultIsReusedAcrossRestart() {
        val sharedStore = InMemoryAlertIdempotencyStore()
        val fcm = FakeChannel(AlertChannelKind.FCM, ChannelResult.Failed("no token"))
        val sms = FakeChannel(AlertChannelKind.SMS, ChannelResult.Failed("no sim"))
        val first = AlertFallback(listOf(fcm, sms), store = sharedStore).dispatch(alert)

        val restartedFcm = FakeChannel(AlertChannelKind.FCM)
        val restartedQueue = FakeChannel(AlertChannelKind.ENCRYPTED_QUEUE)
        val replay = AlertFallback(listOf(restartedFcm, restartedQueue), store = sharedStore).dispatch(alert)

        assertEquals(AlertDispatchStatus.QUEUED, first.status)
        assertFalse(first.deduplicated)
        assertEquals(AlertDispatchStatus.QUEUED, replay.status)
        assertTrue(replay.deduplicated)
        assertNull(replay.deliveredVia)
        assertEquals(0, restartedFcm.calls)
        assertEquals(0, restartedQueue.calls)
    }

    @Test
    fun storeIsWrittenExactlyOncePerKey() {
        val store = CountingStore()
        val fcm = FakeChannel(AlertChannelKind.FCM)
        val fallback = AlertFallback(listOf(fcm), store = store)

        fallback.dispatch(alert)
        fallback.dispatch(alert)
        fallback.dispatch(alert.copy(summary = "same key"))

        assertEquals(1, store.putsFor(alert.idempotencyKey))
        assertEquals(1, fcm.calls)
    }

    private class CountingStore : AlertIdempotencyStore {
        private val delegate = InMemoryAlertIdempotencyStore()
        private val putCounts = mutableMapOf<String, Int>()

        override fun get(key: String): AlertDispatchResult? = delegate.get(key)

        override fun put(key: String, result: AlertDispatchResult) {
            putCounts[key] = (putCounts[key] ?: 0) + 1
            delegate.put(key, result)
        }

        fun putsFor(key: String): Int = putCounts[key] ?: 0
    }

    private class FakeChannel(
        override val kind: AlertChannelKind,
        vararg outcomes: ChannelResult,
    ) : AlertChannel {
        private val remaining = outcomes.toMutableList()
        var calls: Int = 0
            private set

        override fun deliver(alert: OutboundAlert): ChannelResult {
            calls++
            return if (remaining.isEmpty()) {
                ChannelResult.Delivered("accepted")
            } else {
                remaining.removeAt(0)
            }
        }
    }
}
