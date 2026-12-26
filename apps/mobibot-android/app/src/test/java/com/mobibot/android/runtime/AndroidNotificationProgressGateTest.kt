package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidNotificationProgressGateTest {
    @Test
    fun nonRunningAndStoppedServiceNeverEmitsProgress() {
        val gate = AndroidNotificationProgressGate<Any>()
        val first = Any()
        val replacement = Any()
        val events = mutableListOf<Any>()
        val emit: (Any, String) -> Unit = { owner, _ -> events += owner }
        assertFalse(gate.publish("running", 0, emit))
        gate.activate(first)
        assertTrue(gate.publish("running", 0, emit))
        gate.clear()
        assertFalse(gate.publish("late", 1000, emit))
        gate.activate(replacement)
        gate.deactivate(first)
        assertTrue(gate.publish("new", 1001, emit))
        gate.deactivate(replacement)
        assertFalse(gate.publish("late new", 2000, emit))
        assertEquals(listOf(first, replacement), events)
    }

    @Test
    fun progressRefreshesAreBoundedButPauseAndResumeAreImmediate() {
        val gate = AndroidNotificationProgressGate<Any>(250L)
        gate.activate(Any())
        val events = mutableListOf<String>()
        val emit: (Any, String) -> Unit = { _, status -> events += status }
        assertTrue(gate.publish("脚本执行进度：第 1/10 步", 0, emit))
        assertFalse(gate.publish("脚本执行进度：第 2/10 步", 10, emit))
        assertFalse(gate.publish("脚本执行进度：第 1/10 步", 300, emit))
        assertTrue(gate.publish("脚本执行进度：第 3/10 步", 300, emit))
        assertTrue(gate.publish("脚本已暂停：第 4/10 步", 310, emit))
        assertTrue(gate.publish("脚本执行进度：第 4/10 步", 320, emit))
        assertEquals(4, events.size)
    }

    @Test
    fun failedRefreshDoesNotAdvanceRateLimitState() {
        val gate = AndroidNotificationProgressGate<Any>()
        gate.activate(Any())
        val failed = runCatching {
            gate.publish("running", 1) { _, _ -> throw IllegalStateException("notify failed") }
        }
        assertTrue(failed.isFailure)
        assertTrue(gate.publish("running", 2) { _, _ -> })
    }
}
