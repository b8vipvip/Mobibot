package com.mobibot.android.runtime

/** Bound display-only UTF-16 text without splitting a valid Unicode code point. */
internal fun boundedDisplayText(value: String, maxChars: Int): String {
    require(maxChars >= 0)
    val result = StringBuilder(minOf(value.length, maxChars))
    var index = 0
    while (index < value.length && result.length < maxChars) {
        val unit = value[index++]
        if (unit.isHighSurrogate()) {
            if (index < value.length && value[index].isLowSurrogate()) {
                if (result.length + 2 > maxChars) break
                result.append(unit).append(value[index++])
            } else {
                result.append('\uFFFD')
            }
        } else {
            result.append(if (unit.isLowSurrogate()) '\uFFFD' else unit)
        }
    }
    return result.toString()
}
