package com.humanblackbox.mlfusion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** D2: non-consecutive high samples must never confirm an event. */
class HysteresisTest {
    private val high = 0.72f
    private val cancel = 0.40f

    private fun advance(state: HysteresisState, emergency: Float) =
        nextHysteresis(state, emergency, high, cancel)

    @Test
    fun middleBandResetsBothRuns() {
        val afterHigh = advance(HysteresisState(0, 0), 0.80f)
        assertEquals(HysteresisState(1, 0), afterHigh)

        val afterMiddle = advance(afterHigh, 0.55f)
        assertEquals(HysteresisState(0, 0), afterMiddle)
    }

    @Test
    fun highMiddleHighDoesNotConfirm() {
        // Thresholds use three ticks, as SafetyThresholds.DEFAULT does.
        var state = HysteresisState(0, 0)
        state = advance(state, 0.80f)
        state = advance(state, 0.55f)
        state = advance(state, 0.80f)
        assertEquals(1, state.high)
        assertFalse(state.high >= 3)
    }

    @Test
    fun threeConsecutiveHighsConfirm() {
        var state = HysteresisState(0, 0)
        repeat(3) { state = advance(state, 0.80f) }
        assertEquals(3, state.high)
        assertEquals(0, state.low)
        assertTrue(state.high >= 3)
    }

    @Test
    fun threeConsecutiveLowsCancel() {
        var state = HysteresisState(0, 0)
        repeat(3) { state = advance(state, 0.30f) }
        assertEquals(0, state.high)
        assertEquals(3, state.low)
        assertTrue(state.low >= 3)
    }

    @Test
    fun highRunResetsBeforeCancelRun() {
        var state = HysteresisState(0, 0)
        repeat(2) { state = advance(state, 0.80f) }
        state = advance(state, 0.30f)
        assertEquals(HysteresisState(0, 1), state)
    }

    @Test
    fun lowRunResetsBeforeHighRun() {
        var state = HysteresisState(0, 0)
        repeat(2) { state = advance(state, 0.30f) }
        state = advance(state, 0.80f)
        assertEquals(HysteresisState(1, 0), state)
    }
}
