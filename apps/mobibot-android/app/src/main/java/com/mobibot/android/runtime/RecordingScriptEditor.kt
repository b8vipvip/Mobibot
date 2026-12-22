package com.mobibot.android.runtime

import org.json.JSONArray
import org.json.JSONObject

data class RecordingStepSummary(
    val index: Int,
    val action: String,
    val description: String,
    val isWait: Boolean,
)

object RecordingScriptEditor {
    fun describe(source: String): List<RecordingStepSummary> {
        val steps = parseSteps(source)
        return (0 until steps.length()).map { index ->
            val step = steps.getJSONObject(index)
            val action = step.getString("action")
            val params = step.optJSONObject("params") ?: JSONObject()
            RecordingStepSummary(
                index = index,
                action = action,
                description = "$action  ${params}",
                isWait = action == "wait",
            )
        }
    }

    fun deleteStep(source: String, index: Int): String {
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(index in 0 until steps.length()) { "录制步骤索引超出范围" }
        steps.remove(index)
        return document.toString(2)
    }

    fun updateWaitSeconds(source: String, index: Int, seconds: Double): String {
        require(seconds.isFinite() && seconds in 0.0..86400.0) {
            "等待时间必须是 0 到 86400 秒之间的有效数字"
        }
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(index in 0 until steps.length()) { "录制步骤索引超出范围" }
        val step = steps.getJSONObject(index)
        require(step.getString("action") == "wait") { "只能调整 wait 步骤的等待时间" }
        val params = step.getJSONObject("params")
        params.put("seconds", seconds)
        return document.toString(2)
    }

    private fun parseSteps(source: String): JSONArray {
        require(source.isNotBlank()) { "录制脚本不能为空" }
        val document = JSONObject(source)
        require(document.optInt("version", -1) == 1) { "不支持的录制脚本版本" }
        return document.getJSONArray("steps")
    }
}
