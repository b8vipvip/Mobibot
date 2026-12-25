package com.mobibot.android.runtime

/**
 * Small strict structural validator for bounded JSON object documents.
 * JSONObject is used afterwards for values, but neither platform-specific leniency
 * nor duplicate decoded keys may change the meaning of the source.
 */
internal object StrictAndroidJsonObject {
    private const val MAX_DEPTH = 16
    private const val MAX_CHARS = 65_536

    fun requireValid(source: String, maximumChars: Int = MAX_CHARS, maximumDepth: Int = MAX_DEPTH) {
        require(maximumChars > 0 && maximumDepth in 1..64) { "JSON 限制无效" }
        require(source.length <= maximumChars) { "JSON 文档超过大小限制" }
        Parser(source, maximumDepth).validate()
    }

    private class Parser(private val text: String, private val maximumDepth: Int) {
        private var index = 0

        private fun invalid(detail: String): Nothing =
            throw IllegalArgumentException("JSON 格式无效：$detail（位置 $index）")

        private fun peek(): Char? = text.getOrNull(index)

        private fun skipWhitespace() {
            while (peek() == ' ' || peek() == '\t' || peek() == '\r' || peek() == '\n') index++
        }

        private fun take(expected: Char): Boolean {
            if (peek() != expected) return false
            index++
            return true
        }

        private fun expect(expected: Char) {
            if (!take(expected)) invalid("缺少 $expected")
        }

        fun validate() {
            skipWhitespace()
            if (peek() != '{') invalid("根节点必须是对象")
            value(1)
            skipWhitespace()
            if (index != text.length) invalid("对象后存在额外内容")
        }

        private fun value(depth: Int) {
            if (depth > maximumDepth) invalid("嵌套过深")
            skipWhitespace()
            when (peek()) {
                '{' -> objectValue(depth)
                '[' -> arrayValue(depth)
                '"' -> stringValue()
                't' -> literal("true")
                'f' -> literal("false")
                'n' -> literal("null")
                '-' -> numberValue()
                else -> if (isDigit()) numberValue() else invalid("未知值")
            }
        }

        private fun objectValue(depth: Int) {
            expect('{')
            skipWhitespace()
            if (take('}')) return
            val keys = mutableSetOf<String>()
            while (true) {
                skipWhitespace()
                if (peek() != '"') invalid("对象字段名必须使用双引号")
                val key = stringValue()
                if (!keys.add(key)) invalid("重复对象字段")
                skipWhitespace()
                expect(':')
                value(depth + 1)
                skipWhitespace()
                if (take('}')) return
                expect(',')
            }
        }

        private fun arrayValue(depth: Int) {
            expect('[')
            skipWhitespace()
            if (take(']')) return
            while (true) {
                value(depth + 1)
                skipWhitespace()
                if (take(']')) return
                expect(',')
            }
        }

        private fun stringValue(): String {
            expect('"')
            val result = StringBuilder()
            while (true) {
                val ch = peek() ?: invalid("未结束字符串")
                index++
                when {
                    ch == '"' -> {
                        val decoded = result.toString()
                        var i = 0
                        while (i < decoded.length) {
                            val unit = decoded[i++]
                            if (Character.isHighSurrogate(unit)) {
                                if (i >= decoded.length || !Character.isLowSurrogate(decoded[i++])) {
                                    invalid("不完整 Unicode 代理对")
                                }
                            } else if (Character.isLowSurrogate(unit)) {
                                invalid("不完整 Unicode 代理对")
                            }
                        }
                        return decoded
                    }
                    ch == '\\' -> {
                        val escape = peek() ?: invalid("不完整转义")
                        index++
                        when (escape) {
                            '"', '\\', '/' -> result.append(escape)
                            'b' -> result.append('\b')
                            'f' -> result.append('\u000c')
                            'n' -> result.append('\n')
                            'r' -> result.append('\r')
                            't' -> result.append('\t')
                            'u' -> {
                                var code = 0
                                repeat(4) {
                                    val hex = peek() ?: invalid("不完整 Unicode 转义")
                                    index++
                                    val digit = when (hex) {
                                        in '0'..'9' -> hex - '0'
                                        in 'a'..'f' -> hex - 'a' + 10
                                        in 'A'..'F' -> hex - 'A' + 10
                                        else -> invalid("无效 Unicode 转义")
                                    }
                                    code = (code shl 4) or digit
                                }
                                result.append(code.toChar())
                            }
                            else -> invalid("无效字符串转义")
                        }
                    }
                    ch.code < 0x20 -> invalid("字符串包含未转义控制字符")
                    else -> result.append(ch)
                }
            }
        }

        private fun literal(expected: String) {
            if (!text.startsWith(expected, index)) invalid("无效字面值")
            index += expected.length
        }

        private fun isDigit(): Boolean = peek()?.let { it in '0'..'9' } == true

        private fun digits() {
            if (!isDigit()) invalid("数字缺少数位")
            while (isDigit()) index++
        }

        private fun numberValue() {
            val start = index
            take('-')
            if (take('0')) {
                if (isDigit()) invalid("数字有多余前导零")
            } else {
                digits()
            }
            if (take('.')) digits()
            if (take('e') || take('E')) {
                if (!take('+')) take('-')
                digits()
            }
            // JSONObject implementations disagree on exponent overflow
            // (some retain text, others produce non-finite doubles). Reject
            // ambiguity before any platform parser or later opt* coercion.
            val number = text.substring(start, index).toDoubleOrNull()
            if (number == null || !number.isFinite()) invalid("数字必须有限")
        }
    }
}
