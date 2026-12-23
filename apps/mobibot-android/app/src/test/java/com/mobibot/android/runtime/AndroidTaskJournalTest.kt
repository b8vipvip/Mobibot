package com.mobibot.android.runtime

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidTaskJournalTest {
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
    fun completedTasksAreNotMarkedInterrupted() {
        val directory = Files.createTempDirectory("mobibot-task-finished").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val started = journal.start("demo", """{"steps":[]}""", 100L)
            journal.finish(started.id, AndroidTaskJournal.STATUS_CANCELLED, "用户停止", 200L)

            assertNull(journal.recoverInterrupted(300L))
            assertEquals(AndroidTaskJournal.STATUS_CANCELLED, journal.load()?.status)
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
}
