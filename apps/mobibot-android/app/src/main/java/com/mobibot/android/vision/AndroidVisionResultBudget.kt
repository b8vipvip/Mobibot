package com.mobibot.android.vision

import java.nio.charset.StandardCharsets

/** Bounds text and JSON returned over the Android automation bridge. */
internal object AndroidVisionResultBudget {
    const val MAX_RESULT_BYTES = 512 * 1024
    const val MAX_OCR_LINE_CHARS = 4_096
    const val MAX_OCR_TEXT_BYTES = 64 * 1024

    fun addOcrText(text: String, currentBytes: Int): Int {
        require(text.length <= MAX_OCR_LINE_CHARS) {
            "OCR 单行文字超过 4096 字符上限"
        }
        val bytes = text.toByteArray(StandardCharsets.UTF_8).size
        require(currentBytes >= 0 && currentBytes <= MAX_OCR_TEXT_BYTES - bytes) {
            "OCR 文字总量超过 64 KiB 上限"
        }
        return currentBytes + bytes
    }

    fun requireResultWithinBudget(payload: String): String {
        require(payload.toByteArray(StandardCharsets.UTF_8).size <= MAX_RESULT_BYTES) {
            "视觉识别结果超过 512 KiB 传输上限，请缩小搜索区域或减少结果数量"
        }
        return payload
    }
}
