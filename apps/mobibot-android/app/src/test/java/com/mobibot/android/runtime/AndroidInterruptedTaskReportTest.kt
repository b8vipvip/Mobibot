package com.mobibot.android.runtime

import java.nio.file.Files
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidInterruptedTaskReportTest {
    @Test
    fun reportComparesExactBodyButDoesNotAuthorizeReplayOrLeakScriptText() {
        val directory = Files.createTempDirectory("mobibot-interrupted-report").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val source = """{"secret":"sensitive-test-value","steps":[]}"""
            val task = journal.start("demo", source, 100L)
            journal.recordScriptProgress(task.id, """{"type":"step","index":1,"total":2,"action":"tap"}""", 110L)
            val recovered = journal.recoverInterrupted(120L)!!
            val report = AndroidInterruptedTaskReport.build(recovered, source)
            assertTrue(report.summary.contains("脚本正文摘要一致"))
            assertTrue(report.summary.contains("动作结果未知"))
            assertTrue(report.copyText.contains("禁止自动续跑或重放"))
            assertFalse(report.copyText.contains("sensitive-test-value"))
            assertTrue(AndroidInterruptedTaskReport.build(recovered, source + " ").summary.contains("摘要不一致"))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun confirmedFailureAndAmbiguousLegacyProgressDoNotClaimPhysicalSuccess() {
        val directory = Files.createTempDirectory("mobibot-interrupted-report-boundary").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            journal.updateProgress(task.id,
                """{"type":"step_result","index":1,"total":2,"action":"tap","status":"failed","replay_policy":"confirm"}""")
            val recovered = journal.recoverInterrupted()!!
            assertTrue(AndroidInterruptedTaskReport.build(recovered, "").summary.contains("部分设备效果可能已发生"))
            val ambiguous = recovered.copy(progress =
                """{"type":"step_result","index":1,"action":"tap","status":"completed","status":"failed","replay_policy":"confirm"}""")
            val report = AndroidInterruptedTaskReport.build(ambiguous, "{}")
            assertTrue(report.summary.contains("动作结果未知"))
            assertFalse(report.copyText.contains("已记录执行器完成"))
        } finally {
            directory.deleteRecursively()
        }
    }
}
