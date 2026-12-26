package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.assertThrows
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
