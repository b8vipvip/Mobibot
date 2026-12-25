package com.mobibot.android.runtime

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class PythonScriptTaskOutcomeTest {
    @Test
    fun cooperativeCancellationPersistsCancelledInsteadOfSucceeded() {
        val directory = Files.createTempDirectory("mobibot-cancelled-outcome").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val result = """{"status":"cancelled","name":"demo","executed_steps":0}"""
            val outcome = PythonScriptTaskOutcome.persistRuntimeResult(journal, task.id, result)
            assertTrue(outcome.cancelled)
            assertFalse(outcome.succeeded)
            assertEquals(AndroidTaskJournal.STATUS_CANCELLED, journal.load()?.status)
            assertNull(journal.recoverInterrupted())
            assertTrue(outcome.displayMessage().startsWith("脚本已取消"))
            assertTrue(outcome.displayMessage(previous = true).startsWith("上一次脚本已取消"))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun completedResultPersistsSucceeded() {
        val directory = Files.createTempDirectory("mobibot-completed-outcome").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val outcome = PythonScriptTaskOutcome.persistRuntimeResult(
                journal, task.id, """{"status":"completed","executed_steps":1}"""
            )
            assertTrue(outcome.succeeded)
            assertFalse(outcome.cancelled)
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun unknownOrMalformedResultCannotBeClassifiedAsCompleted() {
        listOf("not-json", "{}", """{"status":"running"}""", """{"status":true}""").forEach { result ->
            assertThrows(IllegalStateException::class.java) {
                PythonScriptTaskOutcome.fromRuntimeResult(result)
            }
        }
    }

    @Test
    fun exceptionalFailureIsNotTreatedAsCooperativeCancellation() {
        val outcome = PythonScriptTaskOutcome.failed(IllegalStateException("连接已中断"))
        assertFalse(outcome.succeeded)
        assertFalse(outcome.cancelled)
        assertEquals(PythonScriptTerminalStatus.FAILED, outcome.status)
        assertTrue(outcome.displayMessage().startsWith("脚本执行失败"))
    }
}
