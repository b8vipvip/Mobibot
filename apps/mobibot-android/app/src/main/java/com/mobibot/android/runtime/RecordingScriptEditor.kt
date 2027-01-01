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
        parseSteps(source)
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(index in 0 until steps.length()) { "录制步骤索引超出范围" }
        steps.remove(index)
        validateControlFlow(steps)
        return serializeDocument(document)
    }

    fun updateWaitSeconds(source: String, index: Int, seconds: Double): String {
        parseSteps(source)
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
        return serializeDocument(document)
    }

    fun duplicateStep(source: String, index: Int): String {
        parseSteps(source)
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
        validateControlFlow(updated)
        document.put("steps", updated)
        return serializeDocument(document)
    }

    fun moveStep(source: String, index: Int, targetIndex: Int): String {
        parseSteps(source)
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(index in 0 until steps.length()) { "录制步骤索引超出范围" }
        require(targetIndex in 0 until steps.length()) { "目标步骤索引超出范围" }
        if (index == targetIndex) {
            validateControlFlow(steps)
            return serializeDocument(document)
        }
        val reordered = (0 until steps.length())
            .map { steps.getJSONObject(it) }
            .toMutableList()
        val selected = reordered.removeAt(index)
        reordered.add(targetIndex, selected)
        val updated = JSONArray()
        reordered.forEach { updated.put(it) }
        validateControlFlow(updated)
        document.put("steps", updated)
        return serializeDocument(document)
    }

    fun updateStepParams(source: String, index: Int, paramsSource: String): String {
        parseSteps(source)
        val document = JSONObject(source)
        val steps = document.getJSONArray("steps")
        require(index in 0 until steps.length()) { "录制步骤索引超出范围" }
        val step = steps.getJSONObject(index)
        val action = step.getString("action")
        step.put("params", validateActionParams(action, paramsSource))
        return serializeDocument(document)
    }

    fun insertStep(source: String, index: Int, action: String, paramsSource: String): String {
        parseSteps(source)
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
        validateControlFlow(updated)
        document.put("steps", updated)
        return serializeDocument(document)
    }

    private fun validateActionParams(action: String, paramsSource: String): JSONObject {
        StrictScriptJson.validate(paramsSource)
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
            "tap", "double_tap", "long_press" -> {
                requireCoordinate(params, "x")
                requireCoordinate(params, "y")
            }
            "swipe", "drag" -> listOf("x1", "y1", "x2", "y2").forEach {
                requireCoordinate(params, it)
            }
        }

        when (action) {
            "double_tap" -> if (params.has("interval")) {
                requireFiniteRange(params, "interval", 0.05, 1.0)
            }
            "long_press", "swipe", "drag" ->
                requireFiniteRange(params, "duration", 0.0, Double.MAX_VALUE, exclusiveMin = true)
            "wait" -> requireFiniteRange(params, "seconds", 0.0, Double.MAX_VALUE)
            "text" -> {
                val value = params.opt("value")
                require(
                    value is String || (
                        value is JSONObject &&
                            value.length() == 1 &&
                            value.has("$" + "var") &&
                            value.opt("$" + "var") is String
                    ),
                ) { "text.value 必须是字符串或变量引用" }
            }
            "press" -> require(
                params.opt("keycode") is String && (params.opt("keycode") as String).isNotEmpty(),
            ) { "press.keycode 必须是非空字符串" }
        }

        if (action == "tap_image" || action == "wait_image") {
            require(params.opt("template") is String && (params.opt("template") as String).isNotBlank()) {
                "template 必须是非空资源标识"
            }
            if (params.has("threshold")) requireFiniteRange(params, "threshold", 0.0, 1.0)
            if (params.has("scales")) {
                val scales = params.opt("scales") as? JSONArray
                    ?: throw IllegalArgumentException("scales 必须是数组")
                require(scales.length() in 1..15) { "scales 必须包含 1～15 个数字" }
                for (index in 0 until scales.length()) {
                    requireFiniteRangeValue(scales.get(index), "scales[$index]", 0.25, 4.0)
                }
            }
            if (action == "wait_image") {
                requireFiniteRange(params, "timeout", 0.0, Double.MAX_VALUE, exclusiveMin = true, defaultValue = 10.0)
                requireFiniteRange(params, "interval", 0.0, Double.MAX_VALUE, exclusiveMin = true, defaultValue = 0.5)
            }
        }

        if (action == "tap_color" || action == "wait_color") {
            val rgb = params.opt("rgb") as? JSONArray
                ?: throw IllegalArgumentException("rgb 必须是三通道数组")
            require(rgb.length() == 3) { "rgb 必须是 0～255 整数组成的三通道数组" }
            for (index in 0 until rgb.length()) {
                requireIntegerRange(rgb.get(index), "rgb[$index]", 0, 255)
            }
            val mode = params.opt("mode") ?: "channel"
            require(mode == "channel" || mode == "euclidean") { "mode 必须是 channel 或 euclidean" }
            if (params.has("tolerance")) {
                requireIntegerRange(params.opt("tolerance"), "tolerance", 0, if (mode == "channel") 255 else 442)
            }
            if (action == "wait_color") {
                requireFiniteRange(params, "timeout", 0.0, Double.MAX_VALUE, exclusiveMin = true, defaultValue = 10.0)
                requireFiniteRange(params, "interval", 0.0, Double.MAX_VALUE, exclusiveMin = true, defaultValue = 0.5)
            }
        }

        if (action == "tap_text" || action == "wait_text") {
            require(params.opt("target") is String && (params.opt("target") as String).isNotBlank()) {
                "target 必须是非空文字"
            }
            if (params.has("exact")) require(params.opt("exact") is Boolean) { "exact 必须是布尔值" }
            if (params.has("language")) {
                val language = params.opt("language")
                require(
                    language is String &&
                        language in setOf("zh", "zh-CN", "chi_sim", "chi_sim+eng", "eng"),
                ) { "Android OCR language 不受支持" }
            }
            if (action == "wait_text") {
                requireFiniteRange(params, "timeout", 0.0, Double.MAX_VALUE, exclusiveMin = true, defaultValue = 10.0)
                requireFiniteRange(params, "interval", 0.0, Double.MAX_VALUE, exclusiveMin = true, defaultValue = 0.5)
            }
        }

        if (params.has("region")) requireRegion(params.opt("region"))

        when (action) {
            "set_variable" -> {
                val name = params.opt("name")
                require(name is String && Regex("^[A-Za-z_][A-Za-z0-9_]{0,63}$").matches(name)) {
                    "变量名必须以字母或下划线开头，且只包含字母、数字和下划线"
                }
                validateJsonValue(params.opt("value"), 0)
            }
            "repeat" -> requireIntegerRange(params.opt("count"), "repeat.count", 0, 10000)
            "if" -> {
                val operators = setOf("eq", "ne", "gt", "gte", "lt", "lte", "contains", "not_contains", "truthy")
                val operator = params.opt("operator")
                require(operator is String && operator in operators) { "if.operator 不受支持" }
                validateJsonValue(params.opt("left"), 0)
                validateJsonValue(params.opt("right"), 0)
            }
        }
        return params
    }

    private fun requireCoordinate(params: JSONObject, key: String) {
        requireIntegerRange(params.opt(key), key, 0, Int.MAX_VALUE)
    }

    private fun requireIntegerRange(value: Any?, label: String, minimum: Int, maximum: Int) {
        require(value is Number && value !is Double && value !is Float) { "$label 必须是整数" }
        val integer = try {
            val decimal = BigDecimal(value.toString())
            require(decimal.scale() <= 0) { "$label 必须是整数" }
            decimal.longValueExact()
        } catch (_: ArithmeticException) {
            throw IllegalArgumentException("$label 必须是整数")
        } catch (_: NumberFormatException) {
            throw IllegalArgumentException("$label 必须是整数")
        }
        require(integer in minimum.toLong()..maximum.toLong()) { "$label 超出允许范围" }
    }

    private fun requireFiniteRange(
        params: JSONObject,
        key: String,
        minimum: Double,
        maximum: Double,
        exclusiveMin: Boolean = false,
        defaultValue: Double? = null,
    ) {
        val value = if (params.has(key)) params.opt(key) else defaultValue
        requireFiniteRangeValue(value, key, minimum, maximum, exclusiveMin)
    }

    private fun requireFiniteRangeValue(
        value: Any?,
        label: String,
        minimum: Double,
        maximum: Double,
        exclusiveMin: Boolean = false,
    ) {
        require(value is Number) { "$label 必须是有限数字" }
        val number = try {
            BigDecimal(value.toString())
        } catch (_: NumberFormatException) {
            throw IllegalArgumentException("$label 必须是有限数字")
        }
        require(number.toDouble().isFinite()) { "$label 必须是有限数字" }
        val min = BigDecimal.valueOf(minimum)
        val max = BigDecimal.valueOf(maximum)
        val aboveMinimum = if (exclusiveMin) number > min else number >= min
        require(aboveMinimum && number <= max) { "$label 超出允许范围" }
    }

    private fun requireRegion(value: Any?) {
        val region = value as? JSONArray ?: throw IllegalArgumentException("region 必须是整数数组")
        require(region.length() == 4) { "region 必须是 [x, y, width, height] 整数数组" }
        requireIntegerRange(region.get(0), "region.x", 0, Int.MAX_VALUE)
        requireIntegerRange(region.get(1), "region.y", 0, Int.MAX_VALUE)
        requireIntegerRange(region.get(2), "region.width", 1, Int.MAX_VALUE)
        requireIntegerRange(region.get(3), "region.height", 1, Int.MAX_VALUE)
    }

    private fun validateJsonValue(value: Any?, depth: Int) {
        require(depth <= 64) { "JSON 参数嵌套过深" }
        when (value) {
            null -> throw IllegalArgumentException("JSON 参数不能为空")
            JSONObject.NULL -> Unit
            is String, is Boolean -> Unit
            is Number -> {
                // Python json.loads keeps integer tokens as arbitrary-precision ints.
                // Floating-point tokens are bounded by the strict JSON preflight.
                if (value is Double || value is Float) {
                    require(value.toDouble().isFinite()) { "JSON 数字必须有限" }
                }
            }
            is JSONObject -> {
                val iterator = value.keys()
                while (iterator.hasNext()) {
                    val key = iterator.next()
                    validateJsonValue(value.get(key), depth + 1)
                }
            }
            is JSONArray -> for (index in 0 until value.length()) {
                validateJsonValue(value.get(index), depth + 1)
            }
            else -> throw IllegalArgumentException("参数必须是有效 JSON 数据")
        }
    }

    private data class ControlFrame(
        val action: String,
        val startIndex: Int,
        val elseIndex: Int? = null,
    )

    private fun validateControlFlow(steps: JSONArray) {
        val stack = mutableListOf<ControlFrame>()
        for (index in 0 until steps.length()) {
            val action = steps.getJSONObject(index).getString("action")
            when (action) {
                "repeat", "if" -> stack.add(ControlFrame(action, index))
                "end_repeat" -> {
                    require(stack.lastOrNull()?.action == "repeat") {
                        "第 ${index + 1} 步 end_repeat 没有匹配的 repeat"
                    }
                    stack.removeAt(stack.lastIndex)
                }
                "else" -> {
                    val frame = stack.lastOrNull()
                    require(frame != null && frame.action == "if") {
                        "第 ${index + 1} 步 else 没有匹配的 if，或重复出现"
                    }
                    require(frame.elseIndex == null) {
                        "第 ${index + 1} 步 if 不能包含多个 else"
                    }
                    stack[stack.lastIndex] = frame.copy(elseIndex = index)
                }
                "end_if" -> {
                    require(stack.lastOrNull()?.action == "if") {
                        "第 ${index + 1} 步 end_if 没有匹配的 if"
                    }
                    stack.removeAt(stack.lastIndex)
                }
            }
        }
        val unfinished = stack.lastOrNull()
        require(unfinished == null) {
            "第 ${(unfinished?.startIndex ?: 0) + 1} 步 ${unfinished?.action} 缺少结束标记"
        }
    }

    private fun serializeDocument(document: JSONObject): String {
        val encoded = document.toString(2)
        StrictScriptJson.validate(encoded)
        return encoded
    }

    private fun parseSteps(source: String): JSONArray {
        require(source.isNotBlank()) { "录制脚本不能为空" }
        StrictScriptJson.validate(source)
        val document = JSONObject(source)
        require(document.keys().asSequence().toSet() == setOf("version", "name", "steps")) {
            "脚本必须且只能包含 version、name、steps"
        }
        val version = document.opt("version")
        require(version is Number && version !is Double && version !is Float) {
            "不支持的录制脚本版本"
        }
        val parsedVersion = try {
            val decimal = BigDecimal(version.toString())
            require(decimal.scale() <= 0) { "不支持的录制脚本版本" }
            decimal.intValueExact()
        } catch (_: ArithmeticException) {
            throw IllegalArgumentException("不支持的录制脚本版本")
        } catch (_: NumberFormatException) {
            throw IllegalArgumentException("不支持的录制脚本版本")
        }
        require(parsedVersion == 1) { "不支持的录制脚本版本" }
        val name = document.opt("name")
        require(name is String && name.isNotBlank()) { "脚本名称不能为空" }
        val steps = document.opt("steps") as? JSONArray
            ?: throw IllegalArgumentException("steps 必须是数组")
        require(steps.length() <= 10000) { "单个脚本最多允许 10000 个步骤" }
        for (index in 0 until steps.length()) {
            val step = steps.optJSONObject(index)
                ?: throw IllegalArgumentException("第 ${index + 1} 步格式错误")
            require(step.keys().asSequence().toSet() == setOf("action", "params")) {
                "第 ${index + 1} 步必须且只能包含 action、params"
            }
            val action = step.opt("action")
            require(action is String) { "第 ${index + 1} 步 action 必须是字符串" }
            val params = step.opt("params") as? JSONObject
                ?: throw IllegalArgumentException("第 ${index + 1} 步 params 必须是对象")
            try {
                // Match AutomationScript.from_json: validate every step's action
                // schema and parameter values, not only the envelope shape.
                validateActionParams(action, params.toString())
            } catch (error: IllegalArgumentException) {
                throw IllegalArgumentException("第 ${index + 1} 步参数错误：${error.message}", error)
            }
        }
        return steps
    }
}



/**
 * Strict JSON preflight matching the Python SDK before org.json can normalize
 * duplicate object keys, non-finite numbers, malformed Unicode, or deep input.
 */
private object StrictScriptJson {
    private const val MAX_BYTES = 16 * 1024 * 1024
    private const val MAX_DEPTH = 64

    fun validate(source: String) {
        require(source.length <= MAX_BYTES && source.toByteArray(Charsets.UTF_8).size <= MAX_BYTES) {
            "脚本 JSON 超过 16 MiB 限制"
        }
        Parser(source).parse()
    }

    private class Parser(private val source: String) {
        private var index = 0

        fun parse() {
            skipWhitespace()
            parseValue(0)
            skipWhitespace()
            require(index == source.length) { "脚本 JSON 格式错误" }
        }

        private fun parseValue(depth: Int) {
            require(depth <= MAX_DEPTH) { "脚本 JSON 嵌套过深" }
            skipWhitespace()
            require(index < source.length) { "脚本 JSON 格式错误" }
            when (source[index]) {
                '{' -> parseObject(depth)
                '[' -> parseArray(depth)
                '"' -> parseString()
                't' -> parseLiteral("true")
                'f' -> parseLiteral("false")
                'n' -> parseLiteral("null")
                '-', in '0'..'9' -> parseNumber()
                else -> throw IllegalArgumentException("脚本 JSON 格式错误")
            }
        }

        private fun parseObject(depth: Int) {
            index++
            skipWhitespace()
            if (consume('}')) return
            val keys = mutableSetOf<String>()
            while (true) {
                skipWhitespace()
                require(index < source.length && source[index] == '"') { "脚本 JSON 对象键必须是字符串" }
                val key = parseString()
                require(keys.add(key)) { "脚本 JSON 包含重复字段" }
                skipWhitespace()
                require(consume(':')) { "脚本 JSON 格式错误" }
                parseValue(depth + 1)
                skipWhitespace()
                if (consume('}')) return
                require(consume(',')) { "脚本 JSON 格式错误" }
            }
        }

        private fun parseArray(depth: Int) {
            index++
            skipWhitespace()
            if (consume(']')) return
            while (true) {
                parseValue(depth + 1)
                skipWhitespace()
                if (consume(']')) return
                require(consume(',')) { "脚本 JSON 格式错误" }
            }
        }

        private fun parseString(): String {
            require(consume('"')) { "脚本 JSON 格式错误" }
            val result = StringBuilder()
            while (index < source.length) {
                val char = source[index++]
                when {
                    char == '"' -> {
                        validateUnicode(result)
                        return result.toString()
                    }
                    char == '\\' -> {
                        require(index < source.length) { "脚本 JSON 字符串转义不完整" }
                        when (val escaped = source[index++]) {
                            '"', '\\', '/' -> result.append(escaped)
                            'b' -> result.append('\b')
                            'f' -> result.append('\u000c')
                            'n' -> result.append('\n')
                            'r' -> result.append('\r')
                            't' -> result.append('\t')
                            'u' -> {
                                require(index + 4 <= source.length) { "脚本 JSON Unicode 转义不完整" }
                                val hex = source.substring(index, index + 4)
                                val code = hex.toIntOrNull(16)
                                    ?: throw IllegalArgumentException("脚本 JSON Unicode 转义无效")
                                result.append(code.toChar())
                                index += 4
                            }
                            else -> throw IllegalArgumentException("脚本 JSON 字符串转义无效")
                        }
                    }
                    char.code < 0x20 -> throw IllegalArgumentException("脚本 JSON 字符串包含控制字符")
                    else -> result.append(char)
                }
            }
            throw IllegalArgumentException("脚本 JSON 字符串未闭合")
        }

        private fun validateUnicode(value: CharSequence) {
            var cursor = 0
            while (cursor < value.length) {
                val char = value[cursor]
                if (char.isHighSurrogate()) {
                    require(cursor + 1 < value.length && value[cursor + 1].isLowSurrogate()) {
                        "脚本 JSON 必须是有效 UTF-8 文本"
                    }
                    cursor += 2
                } else {
                    require(!char.isLowSurrogate()) { "脚本 JSON 必须是有效 UTF-8 文本" }
                    cursor++
                }
            }
        }

        private fun parseNumber() {
            val start = index
            if (consume('-')) require(index < source.length) { "脚本 JSON 数字格式错误" }
            if (consume('0')) {
                require(index >= source.length || source[index] !in '0'..'9') { "脚本 JSON 数字格式错误" }
            } else {
                require(index < source.length && source[index] in '1'..'9') { "脚本 JSON 数字格式错误" }
                while (index < source.length && source[index] in '0'..'9') index++
            }
            var floating = false
            if (consume('.')) {
                floating = true
                require(index < source.length && source[index] in '0'..'9') { "脚本 JSON 数字格式错误" }
                while (index < source.length && source[index] in '0'..'9') index++
            }
            if (index < source.length && (source[index] == 'e' || source[index] == 'E')) {
                floating = true
                index++
                if (index < source.length && (source[index] == '+' || source[index] == '-')) index++
                require(index < source.length && source[index] in '0'..'9') { "脚本 JSON 数字格式错误" }
                while (index < source.length && source[index] in '0'..'9') index++
            }
            if (floating) {
                // Python's json.loads converts decimal/exponent tokens with float(),
                // while integer tokens retain arbitrary precision. Avoid constructing
                // a second giant BigDecimal for every integer during preflight.
                val number = source.substring(start, index).toDoubleOrNull()
                require(number != null && number.isFinite()) { "脚本 JSON 数字必须有限" }
            }
        }

        private fun parseLiteral(literal: String) {
            require(source.regionMatches(index, literal, 0, literal.length)) { "脚本 JSON 格式错误" }
            index += literal.length
        }

        private fun skipWhitespace() {
            while (index < source.length && source[index] in charArrayOf(' ', '\t', '\n', '\r')) index++
        }

        private fun consume(expected: Char): Boolean {
            if (index < source.length && source[index] == expected) {
                index++
                return true
            }
            return false
        }
    }
}
