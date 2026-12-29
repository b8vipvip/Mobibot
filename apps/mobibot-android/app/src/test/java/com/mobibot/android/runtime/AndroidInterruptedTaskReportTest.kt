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
    @Test
    fun mismatchedLegacyActionPolicyIsReportedAsUnknownEvidence() {
        val directory = Files.createTempDirectory("mobibot-interrupted-policy-report").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val mismatched = """{"type":"step_result","index":1,"total":1,"action":"tap","status":"completed","replay_policy":"safe","completed_count":1}"""
            journal.updateProgress(task.id, mismatched)
            val recovered = journal.recoverInterrupted()!!
            val report = AndroidInterruptedTaskReport.build(recovered, "{}")
            assertTrue(report.summary.contains("最近动作结果未知"))
            assertFalse(report.summary.contains("已记录执行器完成"))
            assertFalse(report.copyText.contains("已记录执行器完成"))

            val unknown = recovered.copy(progress =
                """{"type":"step_result","index":1,"total":1,"action":"future_action","status":"completed","replay_policy":"confirm","completed_count":1}""")
            val unknownReport = AndroidInterruptedTaskReport.build(unknown, "{}")
            assertTrue(unknownReport.summary.contains("最近动作结果未知"))
            assertFalse(unknownReport.summary.contains("已记录执行器完成"))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun exactProjectPayloadIsBoundAtStartAndLegacyRecordsStayUnknown() {
        val directory = Files.createTempDirectory("mobibot-interrupted-assets").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val assets = """[{"name":"test","contentBase64":"sensitive-asset-fixture"}]"""
            val task = journal.start("demo", "{}", 100L, projectAssetsJson = assets)
            val recovered = journal.recoverInterrupted(120L)!!
            assertTrue(task.projectAssetsSha256 == recovered.projectAssetsSha256)
            val report = AndroidInterruptedTaskReport.build(recovered, "{}", assets)
            assertTrue(report.summary.contains("资源运行载荷摘要一致"))
            assertFalse(report.copyText.contains("sensitive-asset-fixture"))
            assertTrue(AndroidInterruptedTaskReport.build(recovered, "{}", assets + " ").summary.contains("资源运行载荷摘要不一致"))
            assertTrue(AndroidInterruptedTaskReport.build(recovered.copy(projectAssetsSha256 = null), "{}", assets).summary.contains("原任务资源载荷摘要未知"))
            val historical = recovered.copy(projectAssetsSha256 = null, scriptIdentityKnown = false, scriptName = null)
            val historicalReport = AndroidInterruptedTaskReport.build(historical, "{}", assets)
            assertTrue(historicalReport.summary.contains("最新任务脚本身份未知"))
            assertFalse(historicalReport.copyText.contains(recovered.scriptSha256))
            assertFalse(historicalReport.summary.contains("脚本正文摘要一致"))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun reportsExplicitCompletedCountWithoutInferringFromStepIndexOrPhysicalEffect() {
        val directory = Files.createTempDirectory("mobibot-interrupted-count").toFile()
        try {
            val journal = AndroidTaskJournal(directory)
            val task = journal.start("demo", "{}", 100L)
            val progress = """{"type":"step","index":1,"total":2,"action":"tap","completed_count":17}"""
            journal.updateProgress(task.id, progress)
            val recovered = journal.recoverInterrupted()!!
            val report = AndroidInterruptedTaskReport.build(recovered, "{}")
            assertTrue(report.summary.contains("累计完成 17 次步骤"))
            assertTrue(report.summary.contains("动作结果未知"))
            assertTrue(report.copyText.contains("不代表设备动作实际成功"))
            val legacy = recovered.copy(progress = """{"type":"step","index":2,"total":2,"action":"tap"}""")
            assertTrue(AndroidInterruptedTaskReport.build(legacy, "{}").summary.contains("累计完成次数未知"))
            for (invalid in listOf(
                progress.replace("17", "\"17\""),
                progress.replace("17", "-1"),
                progress.replace("17", "100001"),
                """{"type":"step_result","index":1,"total":2,"action":"tap","status":"completed","replay_policy":"confirm","completed_count":0}""",
            )) {
                val invalidReport = AndroidInterruptedTaskReport.build(recovered.copy(progress = invalid), "{}")
                assertTrue(invalidReport.summary.contains("动作结果未知"))
                assertFalse(invalidReport.summary.contains("累计完成 "))
                assertFalse(invalidReport.copyText.contains("已记录执行器完成"))
            }
        } finally {
            directory.deleteRecursively()
        }
    }

}
