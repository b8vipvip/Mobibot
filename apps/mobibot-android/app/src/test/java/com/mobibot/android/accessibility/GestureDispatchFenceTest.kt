package com.mobibot.android.accessibility

import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class GestureDispatchFenceTest {
    @Test
    fun successfulSubmissionWithoutCallbackDoesNotCountAsCompleted() {
        val fence = GestureDispatchFence()
        val old = fence.begin()
        assertEquals(GestureDispatchResult.UNKNOWN, old.await(1))
        assertTrue(fence.isCurrent(old))
        assertTrue(fence.hasOutstanding())
        assertThrows(IllegalStateException::class.java) { fence.begin() }
        fence.finish(old, GestureDispatchResult.COMPLETED)
        // Late success releases the physical fence but never rewrites timeout.
        assertEquals(GestureDispatchResult.UNKNOWN, old.await(1))
        val next = fence.begin()
        fence.finish(old, GestureDispatchResult.CANCELLED)
        assertTrue(fence.isCurrent(next))
        fence.finish(next, GestureDispatchResult.COMPLETED)
        assertEquals(GestureDispatchResult.COMPLETED, next.await(1))
    }

    @Test
    fun completionOrCancellationIsDeliveredToExactWaiter() {
        val fence = GestureDispatchFence()
        val executor = Executors.newSingleThreadExecutor()
        try {
            val first = fence.begin()
            val waiting = executor.submit<GestureDispatchResult> { first.await(2_000) }
            fence.finish(first, GestureDispatchResult.COMPLETED)
            assertEquals(GestureDispatchResult.COMPLETED, waiting.get(2, TimeUnit.SECONDS))
            val second = fence.begin()
            val cancelled = executor.submit<GestureDispatchResult> { second.await(2_000) }
            fence.finish(second, GestureDispatchResult.CANCELLED)
            assertEquals(GestureDispatchResult.CANCELLED, cancelled.get(2, TimeUnit.SECONDS))
            assertFalse(fence.isCurrent(second))
        } finally {
            executor.shutdownNow()
        }
    }

    @Test
    fun feedbackInterruptionDoesNotPermitAnotherUnconfirmedGesture() {
        val fence = GestureDispatchFence()
        val first = fence.begin()
        assertTrue(fence.canDispatch(first))
        fence.interruptWaiter()
        assertFalse(fence.canDispatch(first))
        assertEquals(GestureDispatchResult.UNKNOWN, first.await(1))
        assertThrows(IllegalStateException::class.java) { fence.begin() }
        fence.finish(first, GestureDispatchResult.CANCELLED)
        assertEquals(GestureDispatchResult.UNKNOWN, first.await(1))
        assertTrue(fence.canDispatch(fence.begin()))
    }

    @Test
    fun serviceLossRevokesOutstandingReceiptAndLateOldCallback() {
        val fence = GestureDispatchFence()
        val old = fence.begin()
        fence.invalidate()
        assertEquals(GestureDispatchResult.UNKNOWN, old.await(1))
        val next = fence.begin()
        fence.finish(old, GestureDispatchResult.COMPLETED)
        assertTrue(fence.isCurrent(next))
        fence.finish(next, GestureDispatchResult.REJECTED)
        assertEquals(GestureDispatchResult.REJECTED, next.await(1))
        assertFalse(fence.isCurrent(next))
    }
}
