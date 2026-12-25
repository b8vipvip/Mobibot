package com.mobibot.android.runtime

import java.nio.file.Files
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

    @Test
    fun aLateUnfinishedJournalBecomesReviewableInTheSameCoordinator() {
        val directory = Files.createTempDirectory("mobibot-late-recovery").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val review = AndroidInterruptedTaskReview(null) { id ->
                acknowledgeCurrentJournalReview(journal, id)
            }
            assertNull(review.peek())
            // Simulate a task whose terminal persistence did not complete.
            val task = journal.start("demo", "{}", 100L)
            journal.recordScriptProgress(task.id, """{"type":"step","index":1,"total":1,"action":"tap"}""", 110L)
            val recovered = review.refresh { recoverJournalForReview(journal) }
            assertEquals(task.id, recovered?.id)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertThrows(java.io.IOException::class.java) { journal.start("next", "{}", 200L) }
            review.confirm(task.id)
            assertNull(review.refresh { recoverJournalForReview(journal) })
            assertEquals("next", journal.start("next", "{}", 300L).scriptName)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun confirmationRetriesMissingInterruptedMarkerForExactIdentityOnly() {
        val directory = Files.createTempDirectory("mobibot-retry-recovery-marker").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            // A previous read could identify the running record but failed
            // to write an interrupted marker. Never acknowledge another ID.
            val pending = task.copy(status = AndroidTaskJournal.STATUS_INTERRUPTED)
            val review = AndroidInterruptedTaskReview(pending) { id ->
                acknowledgeCurrentJournalReview(journal, id)
            }
            assertThrows(java.io.IOException::class.java) {
                acknowledgeCurrentJournalReview(journal, "wrong")
            }
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, journal.load()?.status)
            assertEquals(task.id, review.confirm(task.id).id)
            assertEquals(AndroidTaskJournal.STATUS_ACKNOWLEDGED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun failedRefreshDoesNotErasePendingEvidence() {
        val initial = record()
        val review = AndroidInterruptedTaskReview(initial) { }
        assertThrows(java.io.IOException::class.java) {
            review.refresh { throw java.io.IOException("temporary read failure") }
        }
        assertEquals(initial, review.peek())
        review.refresh { null }
        assertNull(review.peek())
    }

    @Test
    fun retainedTerminalAlwaysShowsDurablePendingReviewBeforeOutcomeText() {
        val pending = record()
        val outcome = PythonScriptTaskOutcome(PythonScriptTerminalStatus.CANCELLED, "用户停止")
        val shown = mutableListOf<AndroidTaskRecord>()
        val statuses = mutableListOf<String>()
        presentRetainedTaskTerminal(pending, outcome, "fallback", { shown += it }, { statuses += it })
        assertEquals(listOf(pending), shown)
        assertEquals(emptyList<String>(), statuses)
        presentRetainedTaskTerminal(null, outcome, "fallback", { shown += it }, { statuses += it })
        assertEquals(listOf(outcome.displayMessage(previous = true)), statuses)
        presentRetainedTaskTerminal(null, null, "fallback", { shown += it }, { statuses += it })
        assertEquals("fallback", statuses.last())
        assertEquals(listOf(pending), shown)
    }

}
