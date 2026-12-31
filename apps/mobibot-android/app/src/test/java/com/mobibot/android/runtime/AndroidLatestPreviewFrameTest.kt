package com.mobibot.android.runtime

import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidLatestPreviewFrameTest {
    @Test
    fun blockedUiRetainsOnlyLatestFrameAndSchedulesOnce() {
        val discarded = mutableListOf<Int>()
        val mailbox = AndroidLatestPreviewFrame<Int> { discarded += it }
        val session = mailbox.begin()
        assertTrue(mailbox.offer(session, 0))
        for (frame in 1..1000) {
            assertFalse(mailbox.offer(session, frame))
        }
        assertEquals((0 until 1000).toList(), discarded)
        assertEquals(1000, mailbox.take(session))
        assertTrue(mailbox.offer(session, 1001))
        assertTrue(mailbox.finish(session))
        assertEquals(1001, discarded.last())
        assertNull(mailbox.take(session))
        assertFalse(mailbox.offer(session, 1002))
        assertEquals(1002, discarded.last())
    }

    @Test
    fun oldDrainAndTerminalCannotConsumeOrStopReplacementSession() {
        val discarded = mutableListOf<String>()
        val mailbox = AndroidLatestPreviewFrame<String> { discarded += it }
        val old = mailbox.begin()
        assertTrue(mailbox.offer(old, "old"))
        val current = mailbox.begin()
        assertEquals(listOf("old"), discarded)
        assertTrue(mailbox.offer(current, "current"))
        assertNull(mailbox.take(old))
        assertFalse(mailbox.finish(old))
        assertTrue(mailbox.isActive(current))
        assertEquals("current", mailbox.take(current))
        assertTrue(mailbox.offer(current, "queued"))
        mailbox.close()
        assertFalse(mailbox.isActive(current))
        assertEquals(listOf("old", "queued"), discarded)
    }

    @Test
    fun closeIsTerminalAndDisposesLateFramesExactlyOnce() {
        val discarded = mutableListOf<Int>()
        val mailbox = AndroidLatestPreviewFrame<Int> { discarded += it }
        val session = mailbox.begin()
        assertTrue(mailbox.offer(session, 1))
        mailbox.close()
        mailbox.close()
        assertEquals(listOf(1), discarded)
        assertFalse(mailbox.isActive(session))
        assertFalse(mailbox.offer(session, 2))
        assertEquals(listOf(1, 2), discarded)
        assertThrows(IllegalStateException::class.java) { mailbox.begin() }
    }

    @Test
    fun concurrentOffersAndCloseDisposeEveryFrameExactlyOnce() {
        val disposed = ConcurrentHashMap.newKeySet<Int>()
        val duplicateDisposals = AtomicInteger()
        val mailbox = AndroidLatestPreviewFrame<Int> {
            if (!disposed.add(it)) duplicateDisposals.incrementAndGet()
        }
        val session = mailbox.begin()
        val start = CountDownLatch(1)
        val executor = Executors.newFixedThreadPool(5)
        try {
            val producers = (0 until 4).map { producer ->
                executor.submit {
                    start.await()
                    repeat(1_000) { frame ->
                        mailbox.offer(session, producer * 1_000 + frame)
                    }
                }
            }
            val closer = executor.submit {
                start.await()
                mailbox.close()
            }
            start.countDown()
            producers.forEach { it.get(10, TimeUnit.SECONDS) }
            closer.get(10, TimeUnit.SECONDS)
            mailbox.close()
            assertEquals(4_000, disposed.size)
            assertEquals(0, duplicateDisposals.get())
            assertFalse(mailbox.isActive(session))
        } finally {
            executor.shutdownNow()
        }
    }

    @Test
    fun disposalFailureDoesNotBreakReplacementOrTerminalClose() {
        val mailbox = AndroidLatestPreviewFrame<Int> {
            if (it == 1 || it == 3) error("simulated bitmap recycle failure")
        }
        val session = mailbox.begin()
        assertTrue(mailbox.offer(session, 1))
        assertFalse(mailbox.offer(session, 2))
        assertEquals(2, mailbox.take(session))
        assertTrue(mailbox.offer(session, 3))
        mailbox.close()
        assertThrows(IllegalStateException::class.java) { mailbox.begin() }
    }
}
