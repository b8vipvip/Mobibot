package com.mobibot.android.runtime

import java.security.MessageDigest
import org.json.JSONObject

/** Read-only, intentionally limited evidence for a human checking an interrupted task. */
internal object AndroidInterruptedTaskReport {
    data class Report(val summary: String, val copyText: String)

    fun build(record: AndroidTaskRecord, currentScript: String): Report {
        require(record.status == AndroidTaskJournal.STATUS_INTERRUPTED) { "记录不是待确认的中断任务" }
        val currentDigest = runCatching {
            val bytes = AndroidScriptTransfer.encodeUtf8(currentScript, AndroidScriptStore.MAX_SCRIPT_BYTES)
            MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        }.getOrNull()
        val safeName = record.scriptName?.map { if (it.isISOControl()) ' ' else it }?.joinToString("")?.take(80)
            ?: "任务身份未知"
        val match = when (currentDigest) {
            null -> "当前编辑器脚本身份无法核对"
            record.scriptSha256 -> "当前编辑器脚本正文摘要一致"
            else -> "当前编辑器脚本正文摘要不一致"
        }
        val boundary = boundarySummary(record.progress)
        val limitation = "仅核对脚本正文摘要，不证明资源、变量、设备状态相同；禁止自动续跑或重放。"
        val summary = "上一次脚本任务已中断：$safeName\n$match\n$boundary\n$limitation"
        val copy = buildString {
            appendLine("Mobibot 中断诊断（不含脚本正文或完整日志）")
            appendLine("任务 ID：${record.id}")
            appendLine("脚本名：$safeName")
            appendLine("记录脚本 SHA-256：${record.scriptSha256}")
            appendLine("开始时间(ms)：${record.startedAtMillis}")
            appendLine("更新时间(ms)：${record.updatedAtMillis}")
            appendLine(match)
            appendLine(boundary)
            append(limitation)
        }
        return Report(summary, copy)
    }

    private fun boundarySummary(progress: String?): String {
        val unknown = "最近动作结果未知；没有可核实的完成边界。"
        val event = runCatching {
            val payload = progress ?: return unknown
            StrictAndroidJsonObject.requireValid(payload, maximumChars = 1_000)
            JSONObject(payload)
        }.getOrNull() ?: return unknown
        fun positive(name: String): Int? = when (val value = event.opt(name)) {
            is Int -> value.takeIf { it > 0 }
            is Long -> value.takeIf { it in 1L..Int.MAX_VALUE.toLong() }?.toInt()
            else -> null
        }
        val index = positive("index") ?: return unknown
        val total = positive("total")
        if (event.has("total") && (total == null || index > total)) return unknown
        val action = event.opt("action") as? String ?: return unknown
        if (!action.matches(Regex("[a-z][a-z0-9_]{0,63}"))) return unknown
        val step = if (total != null) "第 $index/$total 步（$action）" else "第 $index 步（$action）"
        return when (event.opt("type")) {
            "step" -> "$step 已记录开始，动作结果未知。"
            "step_result" -> {
                val policy = event.opt("replay_policy")
                if (policy != "safe" && policy != "confirm") return unknown
                when (event.opt("status")) {
                    "completed" -> "$step 已记录执行器完成；实际设备效果仍需核对。"
                    "failed" -> "$step 已记录执行器失败；部分设备效果可能已发生。"
                    else -> unknown
                }
            }
            else -> unknown
        }
    }
}
