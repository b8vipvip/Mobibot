package com.mobibot.android.vision

import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidScreenVisionValidationTest {
    private val invalidPng = byteArrayOf(1, 2, 3)

    @Test
    fun rejectsUnknownColorModeBeforeImageDecode() {
        try {
            AndroidScreenVision.findColor(
                invalidPng, 0, 0, 0, 0, 1, mode = "unknown"
            )
            throw AssertionError("未知找色模式必须被拒绝")
        } catch (error: IllegalArgumentException) {
            assertTrue(error.message.orEmpty().contains("找色模式"))
        }
    }

    @Test
    fun euclideanColorModeUsesItsOwnToleranceRange() {
        try {
            AndroidScreenVision.findColor(
                invalidPng, 0, 0, 0, 443, 1, mode = "euclidean"
            )
            throw AssertionError("超出综合色差范围必须被拒绝")
        } catch (error: IllegalArgumentException) {
            assertTrue(error.message.orEmpty().contains("颜色容差"))
        }
    }

    @Test
    fun rejectsInvalidScaleListBeforeImageDecode() {
        val invalidScales = listOf(
            emptyList(),
            listOf(0.1),
            listOf(4.1),
            listOf(Double.NaN),
            List(16) { 1.0 },
        )
        invalidScales.forEach { scales ->
            try {
                AndroidScreenVision.findImage(
                    invalidPng, invalidPng, 0.9, 1, scales = scales
                )
                throw AssertionError("无效多尺度参数必须被拒绝")
            } catch (error: IllegalArgumentException) {
                assertTrue(error.message.orEmpty().contains("多尺度参数"))
            }
        }
    }
}
