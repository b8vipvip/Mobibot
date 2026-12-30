package com.mobibot.android.runtime

import java.io.File
import java.nio.file.Files
import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.assertThrows
import org.junit.Test
import org.json.JSONObject

class AndroidTaskJournalTest {

    @Test
    fun rejectsNegativeMutationTimestampsWithoutChangingJournalEvidence() {
        val directory = Files.createTempDirectory("mobibot-task-negative-time").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            assertThrows(IllegalArgumentException::class.java) {
                journal.start("invalid-start", "{}", -1L)
            }
            val task = journal.start("running", "{}", 100L)
            val active = File(directory, "active-task.json")
            val original = active.readBytes().toList()
            assertThrows(IllegalArgumentException::class.java) {
                journal.interruptForExternalStop(task.id, "invalid external stop", -1L)
            }
            assertEquals(original, active.readBytes().toList())
            val invalidProgress = """{"type":"step","index":1,"total":1,"action":"tap"}"""

            assertThrows(IllegalArgumentException::class.java) {
                journal.updateProgress(task.id, "progress", -1L)
            }
            assertEquals(original, active.readBytes().toList())
            assertThrows(IllegalArgumentException::class.java) {
                journal.recordScriptProgress(task.id, invalidProgress, -1L)
            }
            assertEquals(original, active.readBytes().toList())
            assertThrows(IllegalArgumentException::class.java) {
                journal.finishRuntimeCompleted(task.id, steps = 0, executed = 0, message = "done", nowMillis = -1L)
            }
            assertEquals(original, active.readBytes().toList())
            assertThrows(IllegalArgumentException::class.java) {
                journal.finishRuntimeFailure(task.id, IllegalStateException("failed"), -1L)
            }
            assertEquals(original, active.readBytes().toList())
            assertThrows(IllegalArgumentException::class.java) {
                journal.finishRuntimeCancelled(task.id, executed = 0, partial = false, message = "cancelled", nowMillis = -1L)
            }
            assertEquals(original, active.readBytes().toList())
            assertThrows(IllegalArgumentException::class.java) {
                journal.finish(task.id, AndroidTaskJournal.STATUS_SUCCEEDED, "done", -1L)
            }
            assertEquals(original, active.readBytes().toList())
            assertThrows(IllegalArgumentException::class.java) {
                journal.recoverInterrupted(-1L)
            }
            assertEquals(original, active.readBytes().toList())

            val interrupted = journal.recoverInterrupted(200L)!!
            val interruptedBytes = active.readBytes().toList()
            assertThrows(IllegalArgumentException::class.java) {
                journal.acknowledgeInterrupted(interrupted.id, -1L)
            }
            assertEquals(interruptedBytes, active.readBytes().toList())
            assertThrows(IllegalArgumentException::class.java) {
                journal.acknowledgeReviewedRecord(interrupted.id, -1L)
            }
            assertEquals(interruptedBytes, active.readBytes().toList())
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun legacyJournalWithoutSchemaVersionRemainsReadableAndIsUpgradedOnWrite() {
        val directory = Files.createTempDirectory("mobibot-task-schema-legacy").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("legacy", "{}", 100L)
            val active = File(directory, "active-task.json")
            val legacy = JSONObject(active.readText()).apply { remove("schemaVersion") }
            active.writeText(legacy.toString())

            assertEquals(task.id, journal.load()?.id)
            journal.updateProgress(task.id, """{"type":"progress","index":1}""", 110L)

            val upgraded = JSONObject(active.readText())
            assertEquals(1, upgraded.getInt("schemaVersion"))
            assertEquals(task.id, journal.load()?.id)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun unsupportedOrMalformedJournalSchemaFailsClosedWithoutChangingEvidence() {
        val directory = Files.createTempDirectory("mobibot-task-schema-future").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            journal.start("current", "{}", 100L)
            val active = File(directory, "active-task.json")
            val original = active.readText()
            val future = JSONObject(original).put("schemaVersion", 999)
            active.writeText(future.toString())
            val unsupportedEvidence = active.readText()

            assertThrows(IOException::class.java) { journal.load() }
            assertThrows(IOException::class.java) { journal.start("replacement", "{}", 200L) }
            assertEquals(unsupportedEvidence, active.readText())

            active.writeText(JSONObject(original).put("schemaVersion", "1").toString())
            val malformedEvidence = active.readText()
            assertThrows(IOException::class.java) { journal.load() }
            assertEquals(malformedEvidence, active.readText())
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun incompatibleActiveSchemaNeverRestoresOlderBackup() {
        val directory = Files.createTempDirectory("mobibot-task-schema-active-backup").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            journal.start("current", "{}", 100L)
            val active = File(directory, "active-task.json")
            val original = active.readText()
            val backup = active.copyTo(File(directory, ".active-task.backup"))
            val backupBytes = backup.readBytes().toList()

            for (version in listOf(2, -1, "1", JSONObject.NULL, true, 1.5)) {
                active.writeText(JSONObject(original).put("schemaVersion", version).toString())
                val activeBytes = active.readBytes().toList()
                assertThrows(IOException::class.java) { journal.load() }
                assertThrows(IOException::class.java) { journal.recoverInterrupted(200L) }
                assertThrows(IOException::class.java) { journal.start("replacement", "{}", 200L) }
                assertEquals(activeBytes, active.readBytes().toList())
                assertEquals(backupBytes, backup.readBytes().toList())
                assertFalse(File(directory, ".active-task.corrupt").exists())
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun incompatibleBackupIsPreservedWithValidMissingOrDamagedActiveRecord() {
        val directory = Files.createTempDirectory("mobibot-task-schema-backup").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("current", "{}", 100L)
            journal.finish(task.id, AndroidTaskJournal.STATUS_SUCCEEDED, "done", 110L)
            val active = File(directory, "active-task.json")
            val original = active.readText()
            val backup = File(directory, ".active-task.backup")
            backup.writeText(JSONObject(original).put("schemaVersion", 2).toString())
            val backupBytes = backup.readBytes().toList()

            assertThrows(IOException::class.java) { journal.load() }
            assertThrows(IOException::class.java) { journal.start("replacement", "{}", 200L) }
            assertEquals(original, active.readText())
            assertEquals(backupBytes, backup.readBytes().toList())

            assertTrue(active.delete())
            assertThrows(IOException::class.java) { journal.load() }
            assertFalse(active.exists())
            assertEquals(backupBytes, backup.readBytes().toList())

            active.writeText("damaged active record")
            assertThrows(IOException::class.java) { journal.load() }
            assertEquals("damaged active record", active.readText())
            assertEquals(backupBytes, backup.readBytes().toList())
            assertFalse(File(directory, ".active-task.corrupt").exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun explicitLegacyVersionIsUpgradedOnRecovery() {
        val directory = Files.createTempDirectory("mobibot-task-schema-v0").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("legacy", "{}", 100L)
            val active = File(directory, "active-task.json")
            active.writeText(JSONObject(active.readText()).put("schemaVersion", 0).toString())
            assertEquals(task, journal.load())
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.recoverInterrupted(200L)?.status)
            assertEquals(1, JSONObject(active.readText()).getInt("schemaVersion"))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun recordsProgressAndSuccessfulCompletion() {
        val directory = Files.createTempDirectory("mobibot-task-journal").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("登录流程", """{"steps":[]}""", 100L)
            assertTrue(started.scriptSha256.matches(Regex("^[a-f0-9]{64}$")))
            journal.updateProgress(started.id, """{"type":"progress","index":1}""", 150L)

            val progressing = journal.load()
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, progressing?.status)
            assertEquals(150L, progressing?.updatedAtMillis)
            assertEquals("""{"type":"progress","index":1}""", progressing?.progress)

            journal.finish(started.id, AndroidTaskJournal.STATUS_SUCCEEDED, "执行完成", 200L)
            val finished = journal.load()
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, finished?.status)
            assertEquals("执行完成", finished?.message)
            assertEquals(200L, finished?.updatedAtMillis)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun marksOrphanedRunningTaskInterruptedWithoutReplayingIt() {
        val directory = Files.createTempDirectory("mobibot-task-recovery").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("下单流程", """{"steps":[]}""", 100L)

            val recovered = journal.recoverInterrupted(500L)

            assertEquals(started.id, recovered?.id)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, recovered?.status)
            assertTrue(recovered?.message?.contains("未自动重放") == true)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertNull(journal.recoverInterrupted(600L))
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun interruptionMessageIdentifiesUnknownInFlightStep() {
        val directory = Files.createTempDirectory("mobibot-task-step-started").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("登录流程", """{"steps":[]}""", 100L)
            journal.updateProgress(
                started.id,
                """{"type":"step","index":2,"action":"tap","total":4}""",
                150L,
            )

            val recovered = journal.recoverInterrupted(200L)

            assertTrue(recovered?.message?.contains("第2步（tap）") == true)
            assertTrue(recovered?.message?.contains("动作结果未知") == true)
            assertTrue(recovered?.message?.contains("未自动重放") == true)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun interruptionMessageIdentifiesLastConfirmedStepOutcome() {
        val directory = Files.createTempDirectory("mobibot-task-step-completed").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("登录流程", """{"steps":[]}""", 100L)
            journal.updateProgress(
                started.id,
                """{"type":"step_result","index":2,"action":"tap","status":"completed","replay_policy":"confirm"}""",
                150L,
            )

            val recovered = journal.recoverInterrupted(200L)

            assertTrue(recovered?.message?.contains("第2步（tap）已完成") == true)
            assertTrue(recovered?.message?.contains("重放策略：confirm") == true)
            assertTrue(recovered?.message?.contains("未自动重放") == true)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun malformedLegacyProgressDoesNotClaimAConfirmedDeviceAction() {
        val directory = Files.createTempDirectory("mobibot-unverified-boundary").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            for (payload in listOf(
                """{"type":"step_result","index":2,"action":"tap","status":"completed","status":"failed","replay_policy":"confirm"}""",
                """{"type":"step_result","index":"2","action":"tap","status":"completed","replay_policy":"confirm"}""",
                """{"type":"step_result","index":2,"total":1,"action":"tap","status":"completed","replay_policy":"confirm"}""",
                """{"type":"step_result","index":2,"action":123,"status":"completed","replay_policy":"confirm"}""",
                """{"type":"step_result","index":2,"action":"tap","status":"completed","replay_policy":false}""",
            )) {
                val task = journal.start("demo", "{}", 100L)
                journal.updateProgress(task.id, payload, 110L)
                val interrupted = journal.recoverInterrupted(120L)!!
                assertTrue(interrupted.message!!.contains("动作结果未知"))
                assertFalse(interrupted.message!!.contains("已完成"))
                assertTrue(interrupted.message!!.contains("未自动重放"))
                journal.acknowledgeInterrupted(interrupted.id, 130L)
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun foregroundServiceLossPersistsInterruptionAndPreventsNewTask() {
        val directory = Files.createTempDirectory("mobibot-task-foreground-loss").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("long-running", """{"steps":[]}""", 100L)
            journal.recordScriptProgress(
                task.id,
                """{"type":"step","index":1,"total":2,"action":"tap"}""",
                120L,
            )

            val interrupted = journal.interruptForExternalStop(
                task.id,
                "前台任务服务意外销毁；人工复核；未自动重放",
                130L,
            )

            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, interrupted.status)
            assertEquals(task.id, journal.load()?.id)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertTrue(journal.load()?.message?.contains("人工复核") == true)
            assertThrows(IOException::class.java) { journal.start("replacement", "{}") }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun foregroundLossCannotOverwriteAnotherTaskOrTerminalState() {
        val directory = Files.createTempDirectory("mobibot-task-external-timeout-guard").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("done", "{}", 100L)
            journal.finish(task.id, AndroidTaskJournal.STATUS_SUCCEEDED, "done", 110L)
            assertThrows(IOException::class.java) {
                journal.interruptForExternalStop(task.id, "late timeout", 120L)
            }
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, journal.load()?.status)
            assertThrows(IOException::class.java) {
                journal.interruptForExternalStop("00000000-0000-0000-0000-000000000000", "stale", 120L)
            }
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun completedTasksAreNotMarkedInterrupted() {
        val directory = Files.createTempDirectory("mobibot-task-finished").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            journal.finish(started.id, AndroidTaskJournal.STATUS_CANCELLED, "用户停止", 200L)

            assertNull(journal.recoverInterrupted(300L))
            assertEquals(AndroidTaskJournal.STATUS_ACKNOWLEDGED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun committedJournalRecordIsStrictlyReadableBeforeBackupRetirement() {
        val directory = Files.createTempDirectory("mobibot-task-commit-readback").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val first = journal.start("first", """{"steps":[]}""", 100L)
            journal.finish(first.id, AndroidTaskJournal.STATUS_SUCCEEDED, "done", 110L)
            val active = File(directory, "active-task.json")
            val backup = File(directory, ".active-task.backup")
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, journal.load()?.status)
            assertFalse(backup.exists())

            val second = journal.start("", """{"steps":[{}]}""", 120L)
            assertNull(journal.load()?.scriptName)
            assertFalse(backup.exists())
            journal.updateProgress(second.id, "", 125L)
            journal.finish(second.id, AndroidTaskJournal.STATUS_FAILED, "", 130L)
            assertEquals(AndroidTaskJournal.STATUS_FAILED, journal.load()?.status)
            assertEquals(second.id, journal.load()?.id)
            assertNull(journal.load()?.progress)
            assertNull(journal.load()?.message)
            assertTrue(active.isFile)
            assertFalse(backup.exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun recoversBackupWhenRecordReplacementWasInterrupted() {
        val directory = Files.createTempDirectory("mobibot-task-backup").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            val active = File(directory, "active-task.json")
            val backup = File(directory, ".active-task.backup")
            assertTrue(active.renameTo(backup))

            assertEquals(started.id, journal.load()?.id)
            assertTrue(active.isFile)
            assertFalse(backup.exists())
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun writeDirectorySyncFailureKeepsPreviousReadableRecordBackup() {
        val directory = Files.createTempDirectory("mobibot-task-write-sync").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val previous = journal.start("previous", "{}", 100L)
            journal.finish(previous.id, AndroidTaskJournal.STATUS_SUCCEEDED, "done", 110L)
            val active = File(directory, "active-task.json")
            val backup = File(directory, ".active-task.backup")
            val previousBytes = active.readBytes().toList()
            var syncAttempted = false
            val failingJournal = AndroidTaskJournal(directory) {
                syncAttempted = true
                throw IOException("模拟目录同步失败")
            }

            assertThrows(IOException::class.java) {
                failingJournal.start("next", "{}", 120L)
            }

            assertTrue(syncAttempted)
            assertEquals(previousBytes, backup.readBytes().toList())
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, journal.load()?.status)
            assertEquals("next", journal.load()?.scriptName)
            assertTrue(active.isFile)
            assertTrue(backup.isFile)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun writeReadbackMismatchKeepsPreviousReadableRecordBackup() {
        val directory = Files.createTempDirectory("mobibot-task-write-readback").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val previous = journal.start("previous", "{}", 100L)
            journal.finish(previous.id, AndroidTaskJournal.STATUS_SUCCEEDED, "done", 110L)
            val active = File(directory, "active-task.json")
            val backup = File(directory, ".active-task.backup")
            val previousBytes = active.readBytes().toList()
            var syncAttempted = false
            val mismatchingJournal = AndroidTaskJournal(directory) {
                syncAttempted = true
                val changed = JSONObject(active.readText()).put("message", "unexpected")
                active.writeText(changed.toString())
            }

            assertThrows(IOException::class.java) {
                mismatchingJournal.start("next", "{}", 120L)
            }

            assertTrue(syncAttempted)
            assertEquals(previousBytes, backup.readBytes().toList())
            assertEquals("unexpected", JSONObject(active.readText()).getString("message"))
            // The active record is readable but differs from the requested commit;
            // keep the previous bytes as recovery evidence without silently rolling back.
            assertEquals(previous.id, JSONObject(backup.readText()).getString("id"))
            assertTrue(previous.id != journal.load()?.id)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun backupRecoverySyncFailureKeepsOriginalBackupAndQuarantine() {
        val directory = Files.createTempDirectory("mobibot-task-restore-sync").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("current", "{}", 100L)
            val active = File(directory, "active-task.json")
            val backup = active.copyTo(File(directory, ".active-task.backup"))
            val backupBytes = backup.readBytes().toList()
            active.writeText("{broken")
            var syncAttempted = false
            val failingJournal = AndroidTaskJournal(directory) {
                syncAttempted = true
                throw IOException("模拟目录同步失败")
            }

            assertThrows(IOException::class.java) { failingJournal.load() }
            assertTrue(syncAttempted)
            assertEquals(backupBytes, backup.readBytes().toList())
            assertEquals("{broken", File(directory, ".active-task.corrupt").readText())
            assertEquals(task.id, AndroidTaskJournal(directory).load()?.id)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun backupRecoveryReadbackMismatchDoesNotRetireLastReadableBackup() {
        val directory = Files.createTempDirectory("mobibot-task-restore-readback").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("current", "{}", 100L)
            val active = File(directory, "active-task.json")
            val backup = File(directory, ".active-task.backup")
            assertTrue(active.renameTo(backup))
            val backupBytes = backup.readBytes().toList()
            var syncAttempted = false
            val failingJournal = AndroidTaskJournal(directory) {
                syncAttempted = true
                val changed = JSONObject(active.readText()).put("message", "different")
                active.writeText(changed.toString())
            }

            assertThrows(IOException::class.java) { failingJournal.load() }
            assertTrue(syncAttempted)
            assertEquals(backupBytes, backup.readBytes().toList())
            assertEquals(task.id, JSONObject(backup.readText()).getString("id"))
            assertEquals("different", JSONObject(active.readText()).getString("message"))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun rejectsPersistedRecordsWithInvalidIdentityStatusHashOrTimes() {
        val invalidMutations = listOf<(JSONObject) -> Unit>(
            { it.put("id", "not-a-uuid") },
            { it.put("status", "resuming") },
            { it.put("scriptSha256", "z".repeat(64)) },
            { it.put("updatedAtMillis", 99L) },
            { it.put("progress", "x".repeat(1_001)) },
            { it.put("message", "x".repeat(5_001)) },
            { it.put("startedAtMillis", "100") },
            { it.put("updatedAtMillis", 101.5) },
            { it.put("updatedAtMillis", true) },
            { it.put("scriptName", 123) },
            { it.put("progress", JSONObject().put("index", 1)) },
            { it.put("message", false) },
        )
        for ((index, mutate) in invalidMutations.withIndex()) {
            val directory = Files.createTempDirectory("mobibot-task-invalid-$index").toFile()
            try {
                val json = JSONObject()
                    .put("id", "00000000-0000-0000-0000-000000000001")
                    .put("scriptName", "demo")
                    .put("scriptSha256", "a".repeat(64))
                    .put("status", AndroidTaskJournal.STATUS_RUNNING)
                    .put("startedAtMillis", 100L)
                    .put("updatedAtMillis", 100L)
                    .put("progress", JSONObject.NULL)
                    .put("message", "脚本已启动")
                mutate(json)
                File(directory, "active-task.json").writeText(json.toString(), Charsets.UTF_8)

                val journal = AndroidTaskJournal(directory)
                assertThrows(IOException::class.java) { journal.load() }
            } finally {
                directory.deleteRecursively()
            }
        }
    }

    @Test
    fun keepsJournalTimestampsMonotonicWhenSystemClockMovesBackwards() {
        val directory = Files.createTempDirectory("mobibot-task-clock").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            journal.updateProgress(started.id, "step 1", 90L)
            assertEquals(100L, journal.load()?.updatedAtMillis)

            journal.finish(started.id, AndroidTaskJournal.STATUS_SUCCEEDED, "完成", 80L)
            assertEquals(100L, journal.load()?.updatedAtMillis)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun keepsTimestampsMonotonicAcrossStepRecoveryAcknowledgementAndExternalStop() {
        val directory = Files.createTempDirectory("mobibot-task-clock-transitions").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("clock", """{"steps":[]}""", 100L)
            journal.recordScriptProgress(
                started.id,
                """{"type":"step","index":1,"total":1,"action":"wait"}""",
                90L,
            )
            assertEquals(100L, journal.load()?.updatedAtMillis)
            journal.recordScriptProgress(
                started.id,
                """{"type":"step_result","index":1,"total":1,"action":"wait","status":"completed","replay_policy":"safe"}""",
                80L,
            )
            assertEquals(100L, journal.load()?.updatedAtMillis)

            val interrupted = journal.recoverInterrupted(70L)!!
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, interrupted.status)
            assertEquals(100L, interrupted.updatedAtMillis)
            journal.acknowledgeInterrupted(interrupted.id, 60L)
            assertEquals(AndroidTaskJournal.STATUS_ACKNOWLEDGED, journal.load()?.status)
            assertEquals(100L, journal.load()?.updatedAtMillis)

            val second = journal.start("external-stop", "{}", 200L)
            val externallyInterrupted = journal.interruptForExternalStop(
                second.id, "external stop", 150L,
            )
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, externallyInterrupted.status)
            assertEquals(200L, externallyInterrupted.updatedAtMillis)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun keepsFailureAndCancellationTimestampsMonotonicWhenClockMovesBackwards() {
        val directory = Files.createTempDirectory("mobibot-task-terminal-clock").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val failed = journal.start("failure", "{}", 300L)
            journal.finishRuntimeFailure(failed.id, IllegalStateException("failure"), 250L)
            assertEquals(AndroidTaskJournal.STATUS_FAILED, journal.load()?.status)
            assertEquals(300L, journal.load()?.updatedAtMillis)

            val cancelled = journal.start("cancelled", "{}", 400L)
            journal.finishRuntimeCancelled(
                cancelled.id, executed = 0, partial = false, message = "cancelled",
                nowMillis = 350L,
            )
            assertEquals(AndroidTaskJournal.STATUS_CANCELLED, journal.load()?.status)
            assertEquals(400L, journal.load()?.updatedAtMillis)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesToPersistProgressWhenActiveRecordIsMissing() {
        val directory = Files.createTempDirectory("mobibot-task-missing-progress").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            assertTrue(File(directory, "active-task.json").delete())

            assertThrows(IOException::class.java) {
                journal.updateProgress(started.id, """{"type":"step","index":1}""", 150L)
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesToPersistProgressForReplacedOrFinishedTask() {
        val directory = Files.createTempDirectory("mobibot-task-stale-progress").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            journal.finish(started.id, AndroidTaskJournal.STATUS_SUCCEEDED, "已完成", 105L)
            val other = journal.start("other", """{"steps":[]}""", 110L)

            assertThrows(IOException::class.java) {
                journal.updateProgress(started.id, """{"type":"step","index":1}""", 120L)
            }
            journal.finish(other.id, AndroidTaskJournal.STATUS_SUCCEEDED, "完成", 115L)
            assertThrows(IOException::class.java) {
                journal.updateProgress(other.id, """{"type":"step","index":1}""", 120L)
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesToPersistProgressAfterTaskHasFinished() {
        val directory = Files.createTempDirectory("mobibot-task-finished-progress").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            journal.finish(started.id, AndroidTaskJournal.STATUS_SUCCEEDED, "完成", 110L)

            assertThrows(IOException::class.java) {
                journal.updateProgress(started.id, """{"type":"step","index":2}""", 120L)
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesToFinishWhenActiveRecordIsMissing() {
        val directory = Files.createTempDirectory("mobibot-task-missing-finish").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            assertTrue(File(directory, "active-task.json").delete())

            assertThrows(IOException::class.java) {
                journal.finish(started.id, AndroidTaskJournal.STATUS_SUCCEEDED, "完成", 150L)
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesToFinishAReplacedTask() {
        val directory = Files.createTempDirectory("mobibot-task-replaced-finish").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("first", """{"steps":[]}""", 100L)
            journal.finish(started.id, AndroidTaskJournal.STATUS_SUCCEEDED, "首次完成", 105L)
            val replacement = journal.start("second", """{"steps":[]}""", 110L)

            assertThrows(IOException::class.java) {
                journal.finish(started.id, AndroidTaskJournal.STATUS_SUCCEEDED, "过期完成", 150L)
            }
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, journal.load()?.status)
            assertEquals(replacement.id, journal.load()?.id)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesToOverwriteAnAlreadyFinishedTask() {
        val directory = Files.createTempDirectory("mobibot-task-finished-overwrite").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            journal.finish(started.id, AndroidTaskJournal.STATUS_SUCCEEDED, "首次完成", 110L)

            assertThrows(IOException::class.java) {
                journal.finish(started.id, AndroidTaskJournal.STATUS_FAILED, "重复失败", 120L)
            }
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, journal.load()?.status)
            assertEquals("首次完成", journal.load()?.message)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesToOverwriteInterruptedTaskUntilItHasBeenReviewed() {
        val directory = Files.createTempDirectory("mobibot-task-unreviewed").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("previous", """{"steps":[]}""", 100L)
            assertThrows(IOException::class.java) {
                journal.start("next", """{"steps":[]}""", 105L)
            }
            journal.recoverInterrupted(110L)

            assertThrows(IOException::class.java) {
                journal.start("next", """{"steps":[]}""", 120L)
            }
            assertEquals(started.id, journal.load()?.id)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)

            journal.acknowledgeInterrupted(started.id, 130L)
            assertEquals(AndroidTaskJournal.STATUS_ACKNOWLEDGED, journal.load()?.status)
            val next = journal.start("next", """{"steps":[]}""", 140L)
            assertEquals("next", next.scriptName)
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesToAcknowledgeMissingReplacedOrNonInterruptedTasks() {
        val directory = Files.createTempDirectory("mobibot-task-invalid-ack").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val running = journal.start("running", """{"steps":[]}""", 100L)
            assertThrows(IOException::class.java) {
                journal.acknowledgeInterrupted(running.id, 110L)
            }
            journal.recoverInterrupted(120L)
            assertThrows(IOException::class.java) {
                journal.acknowledgeInterrupted("00000000-0000-0000-0000-000000000001", 130L)
            }
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            journal.acknowledgeInterrupted(running.id, 140L)
            assertThrows(IOException::class.java) {
                journal.acknowledgeInterrupted(running.id, 150L)
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun restoresValidatedBackupWhenActiveJournalIsCorruptedAndPreservesEvidence() {
        val directory = Files.createTempDirectory("mobibot-task-corrupt-active").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            val active = File(directory, "active-task.json")
            val backup = File(directory, ".active-task.backup")
            assertTrue(active.copyTo(backup).exists())
            active.writeText("{broken-json", Charsets.UTF_8)

            val recovered = journal.load()

            assertEquals(started.id, recovered?.id)
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, recovered?.status)
            assertEquals(started.id, journal.load()?.id)
            assertTrue(File(directory, ".active-task.corrupt").isFile)
            assertFalse(backup.exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun doesNotReplaceCorruptedActiveJournalWithInvalidBackup() {
        val directory = Files.createTempDirectory("mobibot-task-corrupt-both").toFile()
        try {
            AndroidTaskJournal(directory)
            File(directory, "active-task.json").writeText("{broken-active", Charsets.UTF_8)
            File(directory, ".active-task.backup").writeText("{broken-backup", Charsets.UTF_8)

            assertThrows(IOException::class.java) {
                AndroidTaskJournal(directory).load()
            }
            assertTrue(File(directory, "active-task.json").isFile)
            assertTrue(File(directory, ".active-task.backup").isFile)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun rejectsTaskJournalWithMalformedUtf8InsteadOfReplacingInvalidBytes() {
        val directory = Files.createTempDirectory("mobibot-task-invalid-utf8").toFile()
        try {
            File(directory, "active-task.json").writeBytes(byteArrayOf(0xC3.toByte(), 0x28))

            assertThrows(IOException::class.java) {
                AndroidTaskJournal(directory).load()
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun restoresValidBackupWhenActiveTaskJournalContainsMalformedUtf8() {
        val directory = Files.createTempDirectory("mobibot-task-invalid-utf8-backup").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            val active = File(directory, "active-task.json")
            val backup = File(directory, ".active-task.backup")
            assertTrue(active.copyTo(backup).exists())
            active.writeBytes(byteArrayOf(0xC3.toByte(), 0x28))

            val recovered = journal.load()

            assertEquals(started.id, recovered?.id)
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, recovered?.status)
            assertTrue(File(directory, ".active-task.corrupt").isFile)
            assertFalse(backup.exists())
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun formatsTaskFailureWithStackTraceAndEnforcesJournalMessageLimit() {
        fun createFailure(): IllegalStateException {
            return IllegalStateException("脚本运行失败")
        }

        val rendered = AndroidTaskJournal.formatFailure(createFailure())
        assertTrue(rendered.contains("IllegalStateException: 脚本运行失败"))
        assertTrue(
            rendered.contains("formatsTaskFailureWithStackTraceAndEnforcesJournalMessageLimit")
        )
        assertTrue(rendered.length <= 5_000)

        val oversized = AndroidTaskJournal.formatFailure(
            IllegalArgumentException("原因".repeat(10_000))
        )
        assertEquals(5_000, oversized.length)
        assertTrue(oversized.endsWith("…"))
    }

    @Test
    fun persistsFullTaskFailureStackTraceInJournal() {
        val directory = Files.createTempDirectory("mobibot-task-failure-trace").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("失败脚本", """{"steps":[]}""", 100L)
            val diagnostic = AndroidTaskJournal.formatFailure(
                IllegalStateException("设备连接中断")
            )

            journal.finish(started.id, AndroidTaskJournal.STATUS_FAILED, diagnostic, 200L)

            val failed = journal.load()
            assertEquals(AndroidTaskJournal.STATUS_FAILED, failed?.status)
            assertTrue(failed?.message?.contains("IllegalStateException: 设备连接中断") == true)
            assertTrue(failed?.message?.contains("persistsFullTaskFailureStackTraceInJournal") == true)
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun rejectsDanglingJournalDirectoryLinkBeforeCreatingItsTarget() {
        val parent = Files.createTempDirectory("mobibot-task-dangling-directory").toFile()
        val alias = File(parent, "dangling")
        val target = File(parent, "target")
        try {
            Files.createSymbolicLink(alias.toPath(), target.toPath())
            assertThrows(IOException::class.java) { AndroidTaskJournal(alias) }
            assertTrue(Files.isSymbolicLink(alias.toPath()))
            assertFalse(target.exists())
        } finally {
            parent.deleteRecursively()
        }
    }

    @Test
    fun rejectsJournalDirectorySymbolicLinkBeforeCreatingOrReadingRecords() {
        val parent = Files.createTempDirectory("mobibot-task-directory-alias").toFile()
        val target = File(parent, "private")
        val alias = File(parent, "alias")
        try {
            assertTrue(target.mkdir())
            Files.createSymbolicLink(alias.toPath(), target.toPath())
            assertThrows(IOException::class.java) {
                AndroidTaskJournal(alias)
            }
            assertTrue(Files.isSymbolicLink(alias.toPath()))
            assertEquals(emptyList<String>(), target.list()?.toList())
        } finally {
            parent.deleteRecursively()
        }
    }

    @Test
    fun activeJournalAliasCannotReadOrReplaceAnotherRecord() {
        val directory = Files.createTempDirectory("mobibot-task-active-alias").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val active = File(directory, "active-task.json")
            val other = File(directory, "other.json")
            assertTrue(active.renameTo(other))
            val before = other.readBytes().toList()
            Files.createSymbolicLink(active.toPath(), other.toPath())

            assertThrows(IOException::class.java) { journal.load() }
            assertThrows(IOException::class.java) {
                journal.finish(task.id, AndroidTaskJournal.STATUS_SUCCEEDED, "done", 200L)
            }
            assertEquals(before, other.readBytes().toList())
            assertTrue(Files.isSymbolicLink(active.toPath()))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun backupAliasCannotRestoreAnUnrelatedRecord() {
        val directory = Files.createTempDirectory("mobibot-task-backup-alias").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            journal.start("demo", "{}", 100L)
            val active = File(directory, "active-task.json")
            val other = File(directory, "other.json")
            assertTrue(active.renameTo(other))
            val before = other.readBytes().toList()
            val backup = File(directory, ".active-task.backup")
            Files.createSymbolicLink(backup.toPath(), other.toPath())

            assertThrows(IOException::class.java) { journal.load() }
            assertThrows(IOException::class.java) { journal.start("new", "{}", 200L) }
            assertFalse(active.exists())
            assertEquals(before, other.readBytes().toList())
            assertTrue(Files.isSymbolicLink(backup.toPath()))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun quarantineAliasDoesNotRemoveRecoveryEvidence() {
        val directory = Files.createTempDirectory("mobibot-task-quarantine-alias").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            journal.start("demo", "{}", 100L)
            val active = File(directory, "active-task.json")
            val backup = active.copyTo(File(directory, ".active-task.backup"))
            active.writeText("{broken")
            val other = File(directory, "other.json")
            other.writeText("evidence")
            val quarantine = File(directory, ".active-task.corrupt")
            Files.createSymbolicLink(quarantine.toPath(), other.toPath())

            assertThrows(IOException::class.java) { journal.load() }
            assertEquals("{broken", active.readText())
            assertTrue(backup.isFile)
            assertEquals("evidence", other.readText())
            assertTrue(Files.isSymbolicLink(quarantine.toPath()))
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun corruptActiveJournalWithTerminalBackupRequiresExplicitReview() {
        val directory = Files.createTempDirectory("mobibot-terminal-backup-corrupt").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val old = journal.start("old", "{}", 100L)
            journal.finish(old.id, AndroidTaskJournal.STATUS_SUCCEEDED, "previous done", 110L)
            val active = File(directory, "active-task.json")
            val backup = active.copyTo(File(directory, ".active-task.backup"))
            active.writeText("{unknown newer task")

            val restored = journal.load()!!
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, restored.status)
            assertNull(restored.scriptName)
            assertNull(restored.progress)
            assertTrue(restored.message?.contains("最新任务身份与结果未知") == true)
            assertTrue(backup.isFile)
            assertEquals("{unknown newer task", File(directory, ".active-task.corrupt").readText())
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, AndroidTaskJournal(directory).load()?.status)

            assertThrows(IOException::class.java) { journal.start("replacement", "{}", 200L) }
            assertTrue(restored.id != old.id)
            assertThrows(IOException::class.java) {
                journal.acknowledgeReviewedRecord(old.id, 210L)
            }
            assertEquals(restored.id, journal.load()?.id)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            journal.acknowledgeReviewedRecord(restored.id, 210L)
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, journal.start("replacement", "{}", 220L).status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun missingActiveJournalWithOldTerminalBackupCannotBeTreatedAsSuccess() {
        val directory = Files.createTempDirectory("mobibot-terminal-backup-missing").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val old = journal.start("old", "{}", 100L)
            journal.finish(old.id, AndroidTaskJournal.STATUS_CANCELLED, "previous cancelled", 110L)
            val active = File(directory, "active-task.json")
            val backup = File(directory, ".active-task.backup")
            assertTrue(active.renameTo(backup))
            val restored = journal.load()!!
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, restored.status)
            assertTrue(restored.id != old.id)
            assertFalse(restored.scriptIdentityKnown)
            assertNull(restored.projectAssetsSha256)
            assertThrows(IOException::class.java) { journal.acknowledgeReviewedRecord(old.id) }
            assertEquals(restored.id, journal.load()?.id)
            assertTrue(active.isFile)
            assertTrue(backup.isFile)
            assertThrows(IOException::class.java) { journal.start("replacement", "{}", 200L) }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun durableBoundaryIsCompactAndTransientEventsCannotReplaceIt() {
        val directory = Files.createTempDirectory("mobibot-task-boundary").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("fixture", "{}", 100L)
            val started = JSONObject().put("type", "step").put("index", 2)
                .put("total", 4).put("action", "tap").put("name", "中".repeat(5000))
            journal.recordScriptProgress(task.id, started.toString(), 110L)
            val persisted = journal.load()!!.progress!!
            val normalized = JSONObject(persisted)
            assertFalse(normalized.has("name"))
            assertEquals(2, normalized.getInt("index"))
            journal.recordScriptProgress(task.id, """{"type":"breakpoint","index":2}""", 120L)
            assertEquals(persisted, journal.load()?.progress)
            val finished = """{"type":"step_result","index":2,"total":4,"action":"tap","status":"completed","replay_policy":"confirm"}"""
            journal.recordScriptProgress(task.id, finished, 130L)
            journal.recordScriptProgress(task.id, """{"type":"variables"}""", 140L)
            val recovered = journal.recoverInterrupted(150L)
            assertTrue(recovered?.message?.contains("第2步（tap）已完成") == true)
            assertTrue(recovered?.message?.contains("未自动重放") == true)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun refusesResultMatchingOnlyCoercedLegacyStart() {
        val directory = Files.createTempDirectory("mobibot-coerced-start").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val malformed = """{"type":"step","index":"1","total":2,"action":"tap"}"""
            journal.updateProgress(task.id, malformed, 110L)
            assertThrows(IOException::class.java) {
                journal.recordScriptProgress(
                    task.id,
                    """{"type":"step_result","index":1,"total":2,"action":"tap","status":"completed","replay_policy":"confirm"}""",
                    120L,
                )
            }
            assertEquals(malformed, journal.load()?.progress)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun rejectsMismatchedOrDuplicateBoundariesWithoutErasingPreviousEvidence() {
        val directory = Files.createTempDirectory("mobibot-task-boundary-order").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("fixture", "{}", 100L)
            val start = """{"type":"step","index":1,"total":2,"action":"tap"}"""
            val result = """{"type":"step_result","index":1,"total":2,"action":"tap","status":"completed","replay_policy":"confirm"}"""
            assertThrows(IOException::class.java) { journal.recordScriptProgress(task.id, result) }
            journal.recordScriptProgress(task.id, start, 110L)
            val before = journal.load()?.progress
            for (bad in listOf(
                """{"type":"step","index":2,"total":2,"action":"tap"}""",
                """{"type":"step_result","index":2,"total":2,"action":"tap","status":"completed","replay_policy":"confirm"}""",
                """{"type":"step_result","index":1,"total":2,"action":"swipe","status":"completed","replay_policy":"confirm"}""",
                """{"type":"step_result","index":1,"total":2,"action":"tap","status":"running","replay_policy":"confirm"}""",
                """{"type":"step_result","index":"1","total":2,"action":"tap","status":"completed","replay_policy":"confirm"}""",
                "not-json",
            )) {
                assertThrows(IOException::class.java) { journal.recordScriptProgress(task.id, bad) }
                assertEquals(before, journal.load()?.progress)
            }
            journal.recordScriptProgress(task.id, result, 120L)
            assertThrows(IOException::class.java) { journal.recordScriptProgress(task.id, result) }
            // A loop may legitimately return to the same step after a result.
            journal.recordScriptProgress(task.id, start, 130L)
            assertTrue(journal.recoverInterrupted()?.message?.contains("动作结果未知") == true)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun duplicateProgressAndDiskStatusNeverReplaceDurableEvidence() {
        val directory = Files.createTempDirectory("mobibot-duplicate-evidence").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val start = """{"type":"step","index":1,"total":1,"action":"tap"}"""
            journal.recordScriptProgress(task.id, start, 110L)
            val before = journal.load()?.progress
            assertThrows(IOException::class.java) {
                journal.recordScriptProgress(task.id,
                    """{"type":"step_result","index":1,"total":1,"action":"tap","status":"completed","sta\u0074us":"failed","replay_policy":"confirm"}""")
            }
            assertEquals(before, journal.load()?.progress)
            val active = File(directory, "active-task.json")
            val raw = active.readText()
            val changed = raw.replaceFirst("\"status\":\"running\"", "\"status\":\"succeeded\",\"status\":\"running\"")
            assertTrue(changed != raw)
            active.writeText(changed)
            assertThrows(IOException::class.java) { journal.load() }
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun taskPayloadDigestIncludesExactUtf8AcrossChunkBoundaryAndSurvivesReload() {
        val directory = Files.createTempDirectory("mobibot-task-payload").toFile()
        try {
            val assets = "a".repeat(8191) + "😀" + "尾"
            val expected = java.security.MessageDigest.getInstance("SHA-256")
                .digest(assets.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
            val journal = AndroidTaskJournal(directory)
            val record = journal.start("fixture", "{}", 100L, projectAssetsJson = assets)
            assertEquals(expected, record.projectAssetsSha256)
            assertEquals(expected, AndroidTaskJournal(directory).load()?.projectAssetsSha256)
            assertTrue(AndroidTaskJournal(directory).recoverInterrupted(110L)?.scriptIdentityKnown == true)
            val active = File(directory, "active-task.json")
            val persisted = active.readText()
            assertFalse(persisted.contains("a".repeat(100)))
            val legacy = JSONObject(persisted)
            legacy.remove("projectAssetsSha256")
            legacy.remove("scriptIdentityKnown")
            active.writeText(legacy.toString())
            assertNull(journal.load()?.projectAssetsSha256)
            assertTrue(journal.load()?.scriptIdentityKnown == true)
            legacy.put("scriptIdentityKnown", "true")
            active.writeText(legacy.toString())
            assertThrows(IOException::class.java) { journal.load() }
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun concurrentJournalInstancesCanOnlyStartOneTask() {
        val pool = java.util.concurrent.Executors.newFixedThreadPool(2)
        try {
            repeat(8) {
                val dir = Files.createTempDirectory("mobibot-task-cross-instance").toFile()
                try {
                    val first = AndroidTaskJournal(dir)
                    val second = AndroidTaskJournal(dir)
                    val ready = java.util.concurrent.CountDownLatch(2)
                    val start = java.util.concurrent.CountDownLatch(1)
                    val futures = listOf(first, second).mapIndexed { index, journal ->
                        pool.submit<AndroidTaskRecord?> {
                            ready.countDown()
                            check(start.await(5, java.util.concurrent.TimeUnit.SECONDS))
                            try {
                                journal.start("script-$index", "{}", 100L)
                            } catch (_: IOException) {
                                null
                            }
                        }
                    }
                    assertTrue(ready.await(5, java.util.concurrent.TimeUnit.SECONDS))
                    start.countDown()
                    val winners = futures.map { it.get(5, java.util.concurrent.TimeUnit.SECONDS) }.filterNotNull()
                    assertEquals(1, winners.size)
                    assertEquals(winners.single(), AndroidTaskJournal(dir).load())
                    assertFalse(File(dir, ".active-task.backup").exists())
                } finally {
                    dir.deleteRecursively()
                }
            }
        } finally {
            pool.shutdownNow()
        }
    }

    @Test
    fun abnormalJournalDirectoriesAreNeverTreatedAsMissingOrRemoved() {
        for (name in listOf("active-task.json", ".active-task.backup")) {
            val dir = Files.createTempDirectory("mobibot-task-directory").toFile()
            try {
                val abnormal = File(dir, name)
                assertTrue(abnormal.mkdir())
                val journal = AndroidTaskJournal(dir)
                assertThrows(IOException::class.java) { journal.load() }
                assertThrows(IOException::class.java) { journal.start("new", "{}", 100L) }
                assertTrue(abnormal.isDirectory)
                assertEquals(setOf(name), dir.list()!!.toSet())
            } finally {
                dir.deleteRecursively()
            }
        }
    }

    @Test
    fun repeatedCorruptionKeepsBothHistoricalAndCurrentEvidence() {
        val dir = Files.createTempDirectory("mobibot-task-repeated-corruption").toFile()
        try {
            val journal = AndroidTaskJournal(dir)
            val record = journal.start("demo", "{}", 100L)
            val active = File(dir, "active-task.json")
            val backup = active.copyTo(File(dir, ".active-task.backup"))
            val quarantine = File(dir, ".active-task.corrupt")
            quarantine.writeText("historical evidence")
            active.writeText("new corrupted evidence")
            assertThrows(IOException::class.java) { journal.load() }
            assertEquals("historical evidence", quarantine.readText())
            assertEquals("new corrupted evidence", active.readText())
            assertTrue(backup.readText().contains(record.id))
        } finally {
            dir.deleteRecursively()
        }
    }

    @Test
    fun boundedJournalDisplayDoesNotSplitSupplementaryUnicodeOrLoseEvidence() {
        val directory = Files.createTempDirectory("mobibot-unicode-journal").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val name = "a".repeat(79) + "😀"
            val task = journal.start(name, "{}", 100L)
            assertEquals("a".repeat(79), journal.load()?.scriptName)
            val confirmed = """{"type":"step","index":1,"total":1,"action":"tap"}"""
            journal.updateProgress(task.id, confirmed, 110L)
            assertThrows(IllegalArgumentException::class.java) {
                journal.updateProgress(task.id, "x".repeat(1001), 120L)
            }
            assertThrows(IllegalArgumentException::class.java) {
                journal.updateProgress(task.id, "bad" + '\uD800', 120L)
            }
            assertEquals(confirmed, journal.load()?.progress)
            val diagnostic = "x".repeat(4999) + "😀"
            journal.finish(task.id, AndroidTaskJournal.STATUS_FAILED, diagnostic, 130L)
            val recovered = journal.load()
            assertEquals(AndroidTaskJournal.STATUS_FAILED, recovered?.status)
            assertEquals("x".repeat(4999), recovered?.message)
            assertEquals(confirmed, recovered?.progress)
            assertEquals("a😀", boundedDisplayText("a😀b", 3))
            assertEquals("a", boundedDisplayText("a😀b", 2))
            assertEquals("a�b", boundedDisplayText("a" + '\uD800' + "b", 3))
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun danglingJournalPathsCannotEraseEvidenceOrStartReplacementTask() {
        val directory = Files.createTempDirectory("mobibot-journal-dangling").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val missing = File(directory, "missing-target")
            val active = File(directory, "active-task.json")
            Files.createSymbolicLink(active.toPath(), missing.toPath())
            assertThrows(IOException::class.java) { journal.start("one", "{}", 100L) }
            assertThrows(IOException::class.java) { journal.load() }
            assertTrue(Files.isSymbolicLink(active.toPath()))
            Files.delete(active.toPath())

            val task = journal.start("one", "{}", 100L)
            val preserved = active.readBytes().toList()
            val backup = File(directory, ".active-task.backup")
            Files.createSymbolicLink(backup.toPath(), missing.toPath())
            assertThrows(IOException::class.java) { journal.load() }
            assertThrows(IOException::class.java) {
                journal.finish(task.id, AndroidTaskJournal.STATUS_SUCCEEDED, "done", 200L)
            }
            assertEquals(preserved, active.readBytes().toList())
            assertTrue(Files.isSymbolicLink(backup.toPath()))
            assertFalse(missing.exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun replayPolicyMustMatchEveryNativeActionClassification() {
        val directory = Files.createTempDirectory("mobibot-replay-policy-action").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val safeActions = listOf(
                "wait", "wait_image", "wait_color", "wait_text", "set_variable",
                "repeat", "end_repeat", "if", "else", "end_if",
            )
            val confirmActions = listOf(
                "tap", "double_tap", "long_press", "swipe", "drag", "text", "press",
                "tap_image", "tap_color", "tap_text",
            )
            for ((index, action) in safeActions.withIndex()) {
                val task = journal.start("safe-$action", "{}")
                val number = index + 1
                journal.recordScriptProgress(
                    task.id,
                    """{"type":"step","index":$number,"total":$number,"action":"$action"}""",
                )
                val boundary = journal.load()!!.progress
                assertThrows(IOException::class.java) {
                    journal.recordScriptProgress(
                        task.id,
                        """{"type":"step_result","index":$number,"total":$number,"action":"$action","status":"completed","replay_policy":"confirm"}""",
                    )
                }
                assertEquals(boundary, journal.load()!!.progress)
                journal.recordScriptProgress(
                    task.id,
                    """{"type":"step_result","index":$number,"total":$number,"action":"$action","status":"completed","replay_policy":"safe"}""",
                )
                journal.finish(task.id, AndroidTaskJournal.STATUS_FAILED, "test complete")
            }
            for ((index, action) in confirmActions.withIndex()) {
                val task = journal.start("confirm-$action", "{}")
                val number = index + 1
                journal.recordScriptProgress(
                    task.id,
                    """{"type":"step","index":$number,"total":$number,"action":"$action"}""",
                )
                val boundary = journal.load()!!.progress
                assertThrows(IOException::class.java) {
                    journal.recordScriptProgress(
                        task.id,
                        """{"type":"step_result","index":$number,"total":$number,"action":"$action","status":"completed","replay_policy":"safe"}""",
                    )
                }
                assertEquals(boundary, journal.load()!!.progress)
                journal.recordScriptProgress(
                    task.id,
                    """{"type":"step_result","index":$number,"total":$number,"action":"$action","status":"completed","replay_policy":"confirm"}""",
                )
                journal.finish(task.id, AndroidTaskJournal.STATUS_FAILED, "test complete")
            }
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun unknownScriptActionCannotEnterDurableProgressJournal() {
        val directory = Files.createTempDirectory("mobibot-replay-policy-unknown").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("unknown", "{}")
            assertThrows(IOException::class.java) {
                journal.recordScriptProgress(
                    task.id,
                    """{"type":"step","index":1,"total":1,"action":"future_action"}""",
                )
            }
            assertNull(journal.load()!!.progress)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun failedProgressAndChangedTotalCannotBeReplacedByNewStart() {
        val directory = Files.createTempDirectory("mobibot-task-boundary-count").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            journal.recordScriptProgress(task.id, """{"type":"step","index":1,"total":2,"action":"wait"}""")
            journal.recordScriptProgress(task.id, """{"type":"step_result","index":1,"total":2,"action":"wait","status":"completed","replay_policy":"safe"}""")
            assertEquals(1, JSONObject(journal.load()!!.progress!!).getInt("completed_count"))
            val prior = journal.load()!!.progress
            assertThrows(IOException::class.java) {
                journal.recordScriptProgress(task.id, """{"type":"step","index":2,"total":3,"action":"tap"}""")
            }
            assertEquals(prior, journal.load()!!.progress)
            journal.recordScriptProgress(task.id, """{"type":"step","index":2,"total":2,"action":"tap"}""")
            journal.recordScriptProgress(task.id, """{"type":"step_result","index":2,"total":2,"action":"tap","status":"failed","replay_policy":"confirm"}""")
            val failed = journal.load()!!.progress
            assertEquals(1, JSONObject(failed!!).getInt("completed_count"))
            assertThrows(IOException::class.java) {
                journal.recordScriptProgress(task.id, """{"type":"step","index":1,"total":2,"action":"wait"}""")
            }
            assertEquals(failed, journal.load()!!.progress)
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun runtimeFailureWithUncertainPhysicalEffectRequiresExplicitReview() {
        val directory = Files.createTempDirectory("mobibot-runtime-failure-review").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            journal.recordScriptProgress(task.id, """{"type":"step","index":1,"total":1,"action":"tap"}""")
            val boundary = journal.load()!!.progress
            journal.finishRuntimeFailure(task.id, IllegalStateException("设备回执丢失"))
            val pending = journal.load()!!
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, pending.status)
            assertEquals(boundary, pending.progress)
            assertTrue(pending.message!!.contains("人工确认"))
            assertThrows(IOException::class.java) { journal.start("next", "{}") }
            journal.acknowledgeInterrupted(task.id)
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, journal.start("next", "{}").status)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun legacyMismatchedReplayPolicyCannotBeTrustedDuringRecovery() {
        val directory = Files.createTempDirectory("mobibot-legacy-replay-policy").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val mismatchedEffect = journal.start("effect", "{}")
            journal.updateProgress(
                mismatchedEffect.id,
                """{"type":"step_result","index":1,"total":1,"action":"tap","status":"completed","replay_policy":"safe","completed_count":1}""",
            )
            journal.finishRuntimeFailure(mismatchedEffect.id, IllegalStateException("legacy record"))
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertTrue(journal.load()?.message?.contains("人工确认") == true)
            assertFalse(journal.load()?.message?.contains("最近确认") == true)
            assertThrows(IOException::class.java) { journal.start("next", "{}") }
            journal.acknowledgeInterrupted(mismatchedEffect.id)

            val mismatchedSafe = journal.start("safe", "{}")
            journal.updateProgress(
                mismatchedSafe.id,
                """{"type":"step_result","index":1,"total":1,"action":"wait","status":"completed","replay_policy":"confirm","completed_count":1}""",
            )
            journal.finishRuntimeFailure(mismatchedSafe.id, IllegalStateException("legacy record"))
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertTrue(journal.load()?.message?.contains("人工确认") == true)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun safeWaitFailureRemainsFailedButMalformedOrMismatchedOutcomeRequiresReview() {
        val directory = Files.createTempDirectory("mobibot-runtime-failure-type").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val safe = journal.start("safe", "{}")
            journal.recordScriptProgress(safe.id, """{"type":"step","index":1,"total":1,"action":"wait"}""")
            journal.finishRuntimeFailure(safe.id, IllegalStateException("超时"))
            assertEquals(AndroidTaskJournal.STATUS_FAILED, journal.load()?.status)
            val mismatch = journal.start("mismatch", "{}")
            journal.recordScriptProgress(mismatch.id, """{"type":"step","index":1,"total":1,"action":"wait"}""")
            journal.recordScriptProgress(mismatch.id, """{"type":"step_result","index":1,"total":1,"action":"wait","status":"completed","replay_policy":"safe"}""")
            val error = assertThrows(RuntimeCompletionMismatchException::class.java) {
                journal.finishRuntimeCompleted(mismatch.id, steps = 1, executed = 2, message = "contradictory")
            }
            journal.finishRuntimeFailure(mismatch.id, error)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertThrows(IOException::class.java) { journal.start("next", "{}") }
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun failureFormattingDoesNotRenderAnUnboundedStackTraceFirst() {
        val error = object : IllegalStateException("原因".repeat(100_000)) {
            override fun printStackTrace(writer: java.io.PrintWriter?) {
                throw AssertionError("不得调用先完整渲染的堆栈方法")
            }
        }
        val rendered = AndroidTaskJournal.formatFailure(error)
        assertEquals(5_000, rendered.length)
        assertTrue(rendered.endsWith("…"))
        assertTrue(rendered.contains("原因"))
    }

    @Test
    fun failureFormattingKeepsCausesAndSuppressedWithinCycleSafeBudget() {
        val first = IllegalStateException("first")
        val second = IllegalArgumentException("second")
        first.initCause(second)
        second.initCause(first)
        val suppressed = IllegalStateException("suppressed")
        val frame = StackTraceElement("Fixture", "run", "Fixture.kt", 1)
        first.stackTrace = arrayOf(frame)
        second.stackTrace = arrayOf(frame)
        suppressed.stackTrace = arrayOf(frame)
        first.addSuppressed(suppressed)
        val rendered = AndroidTaskJournal.formatFailure(first)
        assertTrue(rendered.contains("Suppressed: java.lang.IllegalStateException: suppressed"))
        assertTrue(rendered.contains("Caused by: java.lang.IllegalArgumentException: second"))
        assertTrue(rendered.contains("循环异常引用") || rendered.endsWith("…"))
        assertTrue(rendered.length <= 5_000)
    }

    @Test
    fun rejectsReplacedJournalRootWithoutMutatingAnotherTask() {
        val parent = Files.createTempDirectory("mobibot-task-root-replaced").toFile()
        try {
            val directory = File(parent, "journal")
            val journal = AndroidTaskJournal(directory)
            val original = journal.start("original", "{}", 100L)
            val preserved = File(parent, "preserved")
            assertTrue(directory.renameTo(preserved))
            val otherDirectory = File(parent, "other")
            val otherJournal = AndroidTaskJournal(otherDirectory)
            val other = otherJournal.start("other", "{}", 100L)
            val active = File(otherDirectory, "active-task.json")
            val before = active.readBytes().toList()
            Files.createSymbolicLink(directory.toPath(), otherDirectory.toPath())

            assertThrows(IOException::class.java) { journal.load() }
            assertThrows(IOException::class.java) { journal.recoverInterrupted(200L) }
            assertThrows(IOException::class.java) { journal.start("new", "{}", 200L) }
            assertThrows(IOException::class.java) {
                journal.updateProgress(other.id, """{"type":"progress","index":1}""", 200L)
            }
            assertThrows(IOException::class.java) {
                journal.finish(other.id, AndroidTaskJournal.STATUS_SUCCEEDED, "完成", 200L)
            }
            assertEquals(before, active.readBytes().toList())
            assertEquals(original.id, AndroidTaskJournal(preserved).load()?.id)
            assertEquals(AndroidTaskJournal.STATUS_RUNNING, otherJournal.load()?.status)
            assertTrue(Files.isSymbolicLink(directory.toPath()))
        } finally {
            parent.deleteRecursively()
        }
    }

    @Test
    fun missingOrNonDirectoryJournalRootDoesNotAllowNewTask() {
        val parent = Files.createTempDirectory("mobibot-task-root-missing").toFile()
        try {
            val directory = File(parent, "journal")
            val journal = AndroidTaskJournal(directory)
            assertNull(journal.load())
            assertTrue(directory.delete())
            assertThrows(IOException::class.java) { journal.load() }
            assertThrows(IOException::class.java) { journal.recoverInterrupted(100L) }
            assertThrows(IOException::class.java) { journal.start("new", "{}", 100L) }
            assertFalse(directory.exists())
            directory.writeText("preserve")
            assertThrows(IOException::class.java) { journal.load() }
            assertThrows(IOException::class.java) { journal.start("new", "{}", 100L) }
            assertEquals("preserve", directory.readText())
        } finally {
            parent.deleteRecursively()
        }
    }

    @Test
    fun externalForegroundStopPersistsInterruptedAndBlocksNewTaskUntilReview() {
        val directory = Files.createTempDirectory("mobibot-external-stop").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("active", "{}", 100L)

            val interrupted = journal.interruptForExternalStop(
                task.id, "foreground service destroyed", 200L,
            )

            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, interrupted.status)
            assertEquals(AndroidTaskJournal.STATUS_INTERRUPTED, journal.load()?.status)
            assertEquals(200L, journal.load()?.updatedAtMillis)
            assertEquals("foreground service destroyed", journal.load()?.message)
            assertThrows(IOException::class.java) { journal.start("must-not-replay", "{}", 300L) }

            journal.acknowledgeInterrupted(task.id, 400L)
            assertEquals(AndroidTaskJournal.STATUS_ACKNOWLEDGED, journal.load()?.status)
            assertEquals("must-not-replay", journal.start("next", "{}", 500L).scriptName)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun externalStopRejectsStaleIdentityAndNeverOverwritesTerminalRecord() {
        val directory = Files.createTempDirectory("mobibot-external-stop-stale").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("active", "{}", 100L)
            val original = File(directory, "active-task.json").readBytes().toList()

            assertThrows(IOException::class.java) {
                journal.interruptForExternalStop("stale-task-id", "stale", 200L)
            }
            assertEquals(original, File(directory, "active-task.json").readBytes().toList())

            journal.finish(task.id, AndroidTaskJournal.STATUS_SUCCEEDED, "completed", 300L)
            val terminal = File(directory, "active-task.json").readBytes().toList()
            assertThrows(IOException::class.java) {
                journal.interruptForExternalStop(task.id, "late destroy callback", 400L)
            }
            assertEquals(terminal, File(directory, "active-task.json").readBytes().toList())
            assertEquals(AndroidTaskJournal.STATUS_SUCCEEDED, journal.load()?.status)
        } finally {
            directory.deleteRecursively()
        }
    }

}
