package com.mobibot.android.runtime

import org.json.JSONObject

/** Only public-safe, fixed status and validated numeric progress reach notifications. */
internal object AndroidScriptNotificationText {
    const val DEFAULT_STATUS = "脚本正在后台执行，返回 Mobibot 查看详细进度。"

    fun summarize(event: String): String {
        val json = try {
            StrictAndroidJsonObject.requireValid(event, maximumChars = 128 * 1024, maximumDepth = 64)
            JSONObject(event)
        } catch (_: Exception) {
            return DEFAULT_STATUS
        }
        val type = json.opt("type")
        if (type != "step" && type != "step_result" && type != "breakpoint") return DEFAULT_STATUS
        fun positive(key: String): Int? = when (val value = json.opt(key)) {
            is Int -> value.takeIf { it in 1..10_000 }
            is Long -> value.takeIf { it in 1L..10_000L }?.toInt()
            else -> null
        }
        val index = positive("index") ?: return DEFAULT_STATUS
        val total = positive("total") ?: return DEFAULT_STATUS
        if (index > total) return DEFAULT_STATUS
        return if (type == "breakpoint") "脚本已暂停：第 $index/$total 步，返回 Mobibot 查看。"
        else "脚本执行进度：第 $index/$total 步，返回 Mobibot 查看。"
    }
}
