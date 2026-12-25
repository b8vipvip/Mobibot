package com.mobibot.android.runtime

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.json.JSONObject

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
    fun cancelledPartialActionIsPreservedAndNeverReportedAsCompleted() {
        val directory = Files.createTempDirectory("mobibot-partial-outcome").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val result = """{"status":"cancelled","name":"demo","executed_steps":0,"partial_effect_possible":true}"""
            val outcome = PythonScriptTaskOutcome.persistRuntimeResult(journal, task.id, result)
            assertTrue(outcome.cancelled)
            assertTrue(outcome.partialEffectPossible)
            assertTrue(outcome.displayMessage().contains("当前步骤已发送部分动作"))
            val stored = JSONObject(journal.load()!!.message!!)
            assertEquals(0, stored.getInt("executed_steps"))
            assertTrue(stored.getBoolean("partial_effect_possible"))
            assertNull(journal.recoverInterrupted())
            assertTrue(PythonScriptTaskOutcome.fromRuntimeResult(stored.toString()).partialEffectPossible)
        } finally {
            directory.deleteRecursively()
        }
        listOf(
            """{"status":"cancelled","name":"demo","executed_steps":0,"partial_effect_possible":"true"}""",
            """{"status":"cancelled","name":"demo","executed_steps":0,"partial_effect_possible":false}""",
            """{"status":"completed","name":"demo","executed_steps":1,"steps":1,"results":1,"partial_effect_possible":true}""",
        ).forEach { payload ->
            assertThrows(IllegalStateException::class.java) {
                PythonScriptTaskOutcome.fromRuntimeResult(payload)
            }
        }
    }

    @Test
    fun completedResultPersistsSucceeded() {
        val directory = Files.createTempDirectory("mobibot-completed-outcome").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val outcome = PythonScriptTaskOutcome.persistRuntimeResult(
                journal, task.id, """{"status":"completed","name":"demo","steps":1,"executed_steps":1,"results":1}"""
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

    @Test
    fun rejectsMalformedCountersAndContradictorySuccessfulResults() {
        val cases = listOf(
            """{"status":"completed","name":"demo","steps":1,"executed_steps":1}""",
            """{"status":"completed","name":"demo","steps":1,"executed_steps":0,"results":0}""",
            """{"status":"completed","name":"demo","steps":0,"executed_steps":1,"results":1}""",
            """{"status":"completed","name":"demo","steps":2,"executed_steps":3,"results":2}""",
            """{"status":"cancelled","name":"demo","executed_steps":true}""",
            """{"status":"cancelled","name":"demo","executed_steps":"1"}""",
            """{"status":"cancelled","name":"demo","executed_steps":1.5}""",
            """{"status":"cancelled","name":"demo","executed_steps":-1}""",
            """{"status":"cancelled","name":"demo","executed_steps":100001}""",
            """{"status":"cancelled","executed_steps":0}""",
        )
        cases.forEach { payload ->
            assertThrows(IllegalStateException::class.java) {
                PythonScriptTaskOutcome.fromRuntimeResult(payload)
            }
        }
    }

    @Test
    fun longDisplayNameCannotTruncateDurableTerminalFacts() {
        val directory = Files.createTempDirectory("mobibot-outcome-bounded").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val result = JSONObject().put("status", "completed")
                .put("name", "中".repeat(6000)).put("steps", 4)
                .put("executed_steps", 10).put("results", 10)
                .put("extra_ui_content", "x".repeat(6000))
            val outcome = PythonScriptTaskOutcome.persistRuntimeResult(journal, task.id, result.toString())
            assertTrue(outcome.succeeded)
            val stored = JSONObject(journal.load()!!.message!!)
            assertEquals(10, stored.getInt("executed_steps"))
            assertEquals(80, stored.getString("name").length)
            assertFalse(stored.has("extra_ui_content"))
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun malformedRuntimeResultDoesNotPersistSuccess() {
        val directory = Files.createTempDirectory("mobibot-outcome-invalid").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            assertThrows(IllegalStateException::class.java) {
                PythonScriptTaskOutcome.persistRuntimeResult(
                    journal, task.id, """{"status":"completed","name":"demo","steps":1,"executed_steps":0,"results":1}"""
                )
            }
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun cancelledBeforeRuntimePersistsCancellationWithoutPhysicalEffectMarker() {
        val directory = Files.createTempDirectory("mobibot-cancelled-before-runtime").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val outcome = PythonScriptTaskOutcome.persistCancelledBeforeRuntime(journal, task.id)
            assertTrue(outcome.cancelled)
            assertFalse(outcome.partialEffectPossible)
            assertEquals(AndroidTaskJournal.STATUS_CANCELLED, journal.load()?.status)
            assertNull(journal.recoverInterrupted())
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun duplicateDecodedTerminalFieldsAreRejectedRatherThanCoerced() {
        assertThrows(IllegalStateException::class.java) {
            PythonScriptTaskOutcome.fromRuntimeResult(
                """{"status":"completed","sta\u0074us":"cancelled","name":"demo","executed_steps":0}"""
            )
        }
    }

    @Test
    fun terminalNameTruncationKeepsUnicodeAndExactCounters() {
        val name = "a".repeat(79) + "😀"
        val result = org.json.JSONObject()
            .put("status", "completed").put("name", name)
            .put("executed_steps", 1).put("steps", 1).put("results", 1).toString()
        val outcome = PythonScriptTaskOutcome.fromRuntimeResult(result)
        StrictAndroidJsonObject.requireValid(outcome.message)
        val normalized = org.json.JSONObject(outcome.message)
        assertEquals("a".repeat(79), normalized.getString("name"))
        assertEquals(1, normalized.getInt("executed_steps"))
        assertEquals(1, normalized.getInt("results"))
        assertEquals(PythonScriptTerminalStatus.COMPLETED, outcome.status)
    }
}
