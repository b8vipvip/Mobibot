package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidInterruptedTaskReviewTest {
    private fun record() = AndroidTaskRecord(
        id = "task",
        scriptName = "demo",
        scriptSha256 = "a".repeat(64),
        status = AndroidTaskJournal.STATUS_INTERRUPTED,
        startedAtMillis = 100,
        updatedAtMillis = 200,
        progress = null,
        message = "结果未知",
    )

    @Test
    fun displayingRecordNeverAcknowledgesAndConfirmationIsOneTime() {
        val calls = mutableListOf<String>()
        val initial = record()
        val review = AndroidInterruptedTaskReview(initial) { calls += it }
        assertEquals(initial, review.peek())
        assertEquals(initial, review.peek())
        assertEquals(emptyList<String>(), calls)
        assertEquals(initial, review.confirm("task"))
        assertEquals(listOf("task"), calls)
        assertNull(review.peek())
        assertThrows(IllegalStateException::class.java) { review.confirm("task") }
    }

    @Test
    fun wrongIdentityCannotAcknowledgeReplacementRecord() {
        val calls = mutableListOf<String>()
        val initial = record()
        val review = AndroidInterruptedTaskReview(initial) { calls += it }
        assertThrows(IllegalStateException::class.java) { review.confirm("old") }
        assertEquals(emptyList<String>(), calls)
        assertEquals(initial, review.peek())
    }

    @Test
    fun persistenceFailureLeavesRecoveryPendingForRetry() {
        val initial = record()
        var fail = true
        val review = AndroidInterruptedTaskReview(initial) {
            if (fail) throw java.io.IOException("storage unavailable")
        }
        assertThrows(java.io.IOException::class.java) { review.confirm("task") }
        assertEquals(initial, review.peek())
        fail = false
        review.confirm("task")
        assertNull(review.peek())
    }
}
