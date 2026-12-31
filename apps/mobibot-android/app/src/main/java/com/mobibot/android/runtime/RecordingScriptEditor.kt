package com.mobibot.android.runtime

import java.math.BigDecimal
import org.json.JSONArray
import org.json.JSONObject

data class RecordingStepSummary(
    val index: Int,
    val action: String,
    val description: String,
    val isWait: Boolean,
)

object RecordingScriptEditor {
    private val REQUIRED_PARAMS = mapOf(
        "tap" to setOf("x", "y"),
        "double_tap" to setOf("x", "y"),
        "long_press" to setOf("x", "y", "duration"),
        "swipe" to setOf("x1", "y1", "x2", "y2", "duration"),
        "drag" to setOf("x1", "y1", "x2", "y2", "duration"),
        "text" to setOf("value"),
        "press" to setOf("keycode"),
        "wait" to setOf("seconds"),
        "tap_image" to setOf("template"),
        "wait_image" to setOf("template"),
        "tap_color" to setOf("rgb"),
        "wait_color" to setOf("rgb"),
        "tap_text" to setOf("target"),
        "wait_text" to setOf("target"),
        "set_variable" to setOf("name", "value"),
        "repeat" to setOf("count"),
        "end_repeat" to emptySet(),
        "if" to setOf("left", "operator", "right"),
        "else" to emptySet(),
        "end_if" to emptySet(),
    )
    private val OPTIONAL_PARAMS = mapOf(
        "double_tap" to setOf("interval"),
        "tap_image" to setOf("threshold", "region", "scales"),
        "wait_image" to setOf("threshold", "timeout", "interval", "region", "scales"),
        "tap_color" to setOf("tolerance", "region", "mode"),
        "wait_color" to setOf("tolerance", "timeout", "interval", "region", "mode"),
        "tap_text" to setOf("exact", "language", "region"),
        "wait_text" to setOf("exact", "language", "timeout", "interval", "region"),
    )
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

    fun duplicateStep(source: String, index: Int): String {
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(steps.length() < 10000) { "单个脚本最多允许 10000 个步骤" }
        require(index in 0 until steps.length()) { "录制步骤索引超出范围" }
        val updated = JSONArray()
        for (stepIndex in 0 until steps.length()) {
            val step = steps.getJSONObject(stepIndex)
            updated.put(step)
            if (stepIndex == index) {
                updated.put(JSONObject(step.toString()))
            }
        }
        document.put("steps", updated)
        return document.toString(2)
    }

    fun moveStep(source: String, index: Int, targetIndex: Int): String {
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(index in 0 until steps.length()) { "录制步骤索引超出范围" }
        require(targetIndex in 0 until steps.length()) { "目标步骤索引超出范围" }
        if (index == targetIndex) return document.toString(2)
        val reordered = (0 until steps.length())
            .map { steps.getJSONObject(it) }
            .toMutableList()
        val selected = reordered.removeAt(index)
        reordered.add(targetIndex, selected)
        val updated = JSONArray()
        reordered.forEach { updated.put(it) }
        document.put("steps", updated)
        return document.toString(2)
    }

    fun updateStepParams(source: String, index: Int, paramsSource: String): String {
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(index in 0 until steps.length()) { "录制步骤索引超出范围" }
        val step = steps.getJSONObject(index)
        val action = step.getString("action")
        step.put("params", validateActionParams(action, paramsSource))
        return document.toString(2)
    }

    fun insertStep(source: String, index: Int, action: String, paramsSource: String): String {
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(steps.length() < 10000) { "单个脚本最多允许 10000 个步骤" }
        require(index in 0..steps.length()) { "插入位置超出范围" }
        val step = JSONObject()
            .put("action", action)
            .put("params", validateActionParams(action, paramsSource))
        val updated = JSONArray()
        for (stepIndex in 0..steps.length()) {
            if (stepIndex == index) updated.put(step)
            if (stepIndex < steps.length()) updated.put(steps.getJSONObject(stepIndex))
        }
        document.put("steps", updated)
        return document.toString(2)
    }

    private fun validateActionParams(action: String, paramsSource: String): JSONObject {
        val params = JSONObject(paramsSource)
        val required = REQUIRED_PARAMS[action]
            ?: throw IllegalArgumentException("暂不支持此动作：$action")
        val allowed = required + OPTIONAL_PARAMS.getOrDefault(action, emptySet())
        val keys = params.keys().asSequence().toSet()
        val missing = required - keys
        require(missing.isEmpty()) { "$action 缺少必要参数：${missing.joinToString()}" }
        val unknown = keys - allowed
        require(unknown.isEmpty()) { "$action 包含未知参数：${unknown.joinToString()}" }
        when (action) {
            "double_tap" -> {
                requireCoordinate(params, "x")
                requireCoordinate(params, "y")
                if (params.has("interval")) requireFiniteRange(params, "interval", 0.05, 1.0)
            }
            "drag" -> {
                listOf("x1", "y1", "x2", "y2").forEach { requireCoordinate(params, it) }
                requireFiniteRange(params, "duration", 0.0, Double.MAX_VALUE, exclusiveMin = true)
            }
        }
        return params
    }

    private fun requireCoordinate(params: JSONObject, key: String) {
        val value = params.opt(key)
        require(value is Number) { "$key 必须是非负整数" }
        val integer = try {
            BigDecimal(value.toString()).longValueExact()
        } catch (_: ArithmeticException) {
            throw IllegalArgumentException("$key 必须是非负整数")
        } catch (_: NumberFormatException) {
            throw IllegalArgumentException("$key 必须是非负整数")
        }
        require(integer in 0..Int.MAX_VALUE.toLong()) { "$key 必须是非负整数" }
    }

    private fun requireFiniteRange(
        params: JSONObject,
        key: String,
        minimum: Double,
        maximum: Double,
        exclusiveMin: Boolean = false,
    ) {
        val value = params.opt(key)
        require(value is Number) { "$key 必须是有限数字" }
        val number = try {
            BigDecimal(value.toString())
        } catch (_: NumberFormatException) {
            throw IllegalArgumentException("$key 必须是有限数字")
        }
        val min = BigDecimal.valueOf(minimum)
        val max = BigDecimal.valueOf(maximum)
        val aboveMinimum = if (exclusiveMin) number > min else number >= min
        require(aboveMinimum && number <= max) { "$key 超出允许范围" }
    }

    private fun parseSteps(source: String): JSONArray {
        require(source.isNotBlank()) { "录制脚本不能为空" }
        val document = JSONObject(source)
        require(document.optInt("version", -1) == 1) { "不支持的录制脚本版本" }
        return document.getJSONArray("steps")
    }
}
