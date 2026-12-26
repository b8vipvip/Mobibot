package com.mobibot.android.runtime

import java.util.Collections
import java.util.IdentityHashMap

/**
 * Render diagnostic stack evidence directly within the stored message budget.
 * Do not materialize Throwable.stackTraceToString() (which can include arbitrary
 * large messages, deeply nested causes and suppressed exceptions).
 */
internal fun boundedTaskFailure(error: Throwable, maxChars: Int): String {
    require(maxChars > 0)
    val out = StringBuilder(minOf(maxChars, 256))
    val seen = Collections.newSetFromMap(IdentityHashMap<Throwable, Boolean>())
    var truncated = false

    fun markTruncated() {
        if (truncated) return
        truncated = true
        if (out.length >= maxChars) {
            val prefix = boundedDisplayText(out.toString(), maxChars - 1)
            out.setLength(0)
            out.append(prefix)
        }
        out.append('…')
    }

    fun append(text: String) {
        if (truncated || text.isEmpty()) return
        val remaining = maxChars - out.length
        if (text.length <= remaining) {
            out.append(boundedDisplayText(text, remaining))
        } else {
            out.append(boundedDisplayText(text, maxOf(0, remaining - 1)))
            markTruncated()
        }
    }

    fun render(current: Throwable, prefix: String, depth: Int) {
        if (truncated) return
        if (depth >= 32) {
            markTruncated()
            return
        }
        append(prefix)
        if (!seen.add(current)) {
            append("[循环异常引用]\n")
            return
        }
        append(current.javaClass.name)
        val message = runCatching { current.message }.getOrNull()
        if (!message.isNullOrEmpty()) {
            append(": ")
            append(message)
        }
        append("\n")
        if (truncated) return
        for (frame in runCatching { current.stackTrace }.getOrElse { emptyArray() }) {
            append("\tat ")
            append(frame.className)
            append(".")
            append(frame.methodName)
            append("(")
            val file = frame.fileName
            when {
                frame.isNativeMethod -> append("Native Method")
                file == null -> append("Unknown Source")
                else -> {
                    append(file)
                    if (frame.lineNumber >= 0) {
                        append(":")
                        append(frame.lineNumber.toString())
                    }
                }
            }
            append(")\n")
            if (truncated) return
        }
        for (suppressed in runCatching { current.suppressed }.getOrElse { emptyArray() }) {
            render(suppressed, "Suppressed: ", depth + 1)
            if (truncated) return
        }
        runCatching { current.cause }.getOrNull()?.let { render(it, "Caused by: ", depth + 1) }
    }

    render(error, "", 0)
    return out.toString()
}
