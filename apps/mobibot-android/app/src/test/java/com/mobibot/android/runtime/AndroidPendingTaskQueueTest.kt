package com.mobibot.android.runtime

import java.util.concurrent.CountDownLatch
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidPendingTaskQueueTest {
    @Test
    fun boundedQueueSkipsClosedPassiveWorkButStillDrainsReservedCleanup() {
        val closed = AtomicBoolean(false)
        val queue = AndroidPendingTaskQueue(closed::get, maximumPending = 2)
        val started = CountDownLatch(1)
        val release = CountDownLatch(1)
        val passive = AtomicInteger()
        val reserved = AtomicInteger()
        try {
            queue.execute {
                started.countDown()
                release.await()
            }
            assertTrue(started.await(5, TimeUnit.SECONDS))
            queue.executeIfOpen { passive.incrementAndGet() }
            queue.execute { reserved.incrementAndGet() }
            assertThrows(RejectedExecutionException::class.java) {
                queue.executeIfOpen { passive.incrementAndGet() }
            }
            closed.set(true)
            queue.shutdown()
            release.countDown()
            assertTrue(queue.awaitTermination(5, TimeUnit.SECONDS))
            assertEquals(0, passive.get())
            assertEquals(1, reserved.get())
        } finally {
            closed.set(true)
            release.countDown()
            queue.shutdown()
            queue.awaitTermination(5, TimeUnit.SECONDS)
        }
    }

    @Test
    fun activePassiveRequestRunsNormallyAndClosedQueueRejectsSubmissions() {
        val closed = AtomicBoolean(false)
        val queue = AndroidPendingTaskQueue(closed::get, maximumPending = 1)
        val done = CountDownLatch(1)
        try {
            queue.executeIfOpen { done.countDown() }
            assertTrue(done.await(5, TimeUnit.SECONDS))
            closed.set(true)
            queue.shutdown()
            assertThrows(RejectedExecutionException::class.java) { queue.execute {} }
        } finally {
            queue.shutdown()
            queue.awaitTermination(5, TimeUnit.SECONDS)
        }
    }

    @Test
    fun terminalCleanupRunsOnceAfterSaturatedReservedWork() {
        val closed = AtomicBoolean(false)
        val queue = AndroidPendingTaskQueue(closed::get, maximumPending = 2)
        val started = CountDownLatch(1)
        val release = CountDownLatch(1)
        val events = java.util.Collections.synchronizedList(mutableListOf<String>())
        val caller = Thread.currentThread()
        try {
            queue.execute {
                started.countDown()
                release.await()
                events.add("active")
            }
            assertTrue(started.await(5, TimeUnit.SECONDS))
            queue.executeIfOpen { events.add("passive") }
            queue.execute { events.add("reserved") }
            assertThrows(RejectedExecutionException::class.java) { queue.execute {} }
            closed.set(true)
            queue.shutdown {
                check(Thread.currentThread() !== caller)
                events.add("terminal")
            }
            queue.shutdown { events.add("duplicate") }
            release.countDown()
            assertTrue(queue.awaitTermination(5, TimeUnit.SECONDS))
            assertEquals(listOf("active", "reserved", "terminal"), events)
        } finally {
            closed.set(true)
            release.countDown()
            queue.shutdown()
            queue.awaitTermination(5, TimeUnit.SECONDS)
        }
    }
}
