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
            journal.recordScriptProgress(task.id, """{"type":"step","index":1,"total":1,"action":"double_tap"}""")
            val result = """{"status":"cancelled","name":"demo","executed_steps":0,"partial_effect_possible":true}"""
            val outcome = PythonScriptTaskOutcome.persistRuntimeResult(journal, task.id, result)
            assertTrue(outcome.cancelled)
            assertTrue(outcome.partialEffectPossible)
            assertTrue(outcome.displayMessage().contains("当前步骤已发送部分动作"))
            val stored = JSONObject(journal.load()!!.message!!)
            assertEquals(0, stored.getInt("executed_steps"))
            assertTrue(stored.getBoolean("partial_effect_possible"))
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertTrue(outcome.displayMessage().contains("人工确认中断记录"))
            assertThrows(java.io.IOException::class.java) { journal.start("next", "{}") }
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
            recordCompleted(journal, task.id, total = 1, count = 1)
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
            recordCompleted(journal, task.id, total = 4, count = 10)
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

    private fun recordCompleted(journal: AndroidTaskJournal, id: String, total: Int, count: Int) {
        repeat(count) { n ->
            val index = (n % total) + 1
            journal.recordScriptProgress(id, """{"type":"step","index":$index,"total":$total,"action":"wait"}""")
            journal.recordScriptProgress(id, """{"type":"step_result","index":$index,"total":$total,"action":"wait","status":"completed","replay_policy":"safe"}""")
        }
    }

    @Test
    fun successfulTerminalRequiresMatchingDurableCompletionAndRejectsOpenStep() {
        val directory = Files.createTempDirectory("mobibot-outcome-count").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            fun complete(count: Int) = PythonScriptTaskOutcome.persistRuntimeResult(
                journal, task.id, """{"status":"completed","name":"demo","steps":2,"executed_steps":$count,"results":$count}"""
            )
            assertThrows(IllegalStateException::class.java) { complete(1) }
            recordCompleted(journal, task.id, total = 2, count = 1)
            assertThrows(IllegalStateException::class.java) { complete(2) }
            journal.recordScriptProgress(task.id, """{"type":"step","index":2,"total":2,"action":"wait"}""")
            assertThrows(IllegalStateException::class.java) { complete(1) }
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, journal.load()?.status)
            journal.recordScriptProgress(task.id, """{"type":"step_result","index":2,"total":2,"action":"wait","status":"completed","replay_policy":"safe"}""")
            assertTrue(complete(2).succeeded)
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun missingJournalNeverTurnsRuntimeCompletionClaimIntoSuccessfulOutcome() {
        val directory = Files.createTempDirectory("mobibot-outcome-missing-journal").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val outcome = PythonScriptTaskOutcome.persistRuntimeResult(
                journal, "missing",
                """{"status":"completed","name":"demo","steps":0,"executed_steps":0,"results":0}""",
            )
            assertFalse(outcome.succeeded)
            assertTrue(outcome.message.contains("无法核实"))
            assertNull(journal.load())
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun cancelledOpenPhysicalStepRequiresReviewEvenWithoutPositivePartialMarker() {
        val directory = Files.createTempDirectory("mobibot-cancel-open-effect").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}")
            journal.recordScriptProgress(task.id, """{"type":"step","index":1,"total":1,"action":"tap"}""")
            val outcome = PythonScriptTaskOutcome.persistRuntimeResult(
                journal, task.id, """{"status":"cancelled","name":"demo","executed_steps":0}"""
            )
            assertTrue(outcome.cancelled)
            assertFalse(outcome.partialEffectPossible)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertThrows(java.io.IOException::class.java) { journal.start("next", "{}") }
            journal.acknowledgeInterrupted(task.id)
            val safe = journal.start("safe", "{}")
            journal.recordScriptProgress(safe.id, """{"type":"step","index":1,"total":1,"action":"wait"}""")
            PythonScriptTaskOutcome.persistRuntimeResult(
                journal, safe.id, """{"status":"cancelled","name":"demo","executed_steps":0}"""
            )
            assertEquals(AndroidTaskJournal.STATUS_CANCELLED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun cancelledCountCannotContradictDurableCompletedSteps() {
        val directory = Files.createTempDirectory("mobibot-cancel-count").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}")
            recordCompleted(journal, task.id, total = 2, count = 1)
            val error = assertThrows(RuntimeCompletionMismatchException::class.java) {
                PythonScriptTaskOutcome.persistRuntimeResult(
                    journal, task.id, """{"status":"cancelled","name":"demo","executed_steps":0}"""
                )
            }
            journal.finishRuntimeFailure(task.id, error)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun failureDisplayMessageIsBoundedWithoutSplittingUnicode() {
        val raw = "错误" + "📱".repeat(10_000)
        val outcome = PythonScriptTaskOutcome.failed(IllegalStateException(raw))
        assertEquals(PythonScriptTerminalStatus.FAILED, outcome.status)
        assertTrue(outcome.message.length <= 5_000)
        assertTrue(outcome.message.endsWith("…"))
        AndroidScriptTransfer.encodeUtf8(outcome.message, 4 * 5_000)
    }
}
