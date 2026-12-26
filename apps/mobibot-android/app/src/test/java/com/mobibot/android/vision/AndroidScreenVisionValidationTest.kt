package com.mobibot.android.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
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
    @Test
    fun acceptsReasonableVisionImageDimensions() {
        validateAndroidVisionImageDimensions(4_096, 4_096)
    }

    @Test
    fun rejectsNonPositiveVisionImageDimensions() {
        listOf(0 to 10, 10 to 0, -1 to 10, 10 to -1).forEach { (width, height) ->
            try {
                validateAndroidVisionImageDimensions(width, height)
                throw AssertionError("无效图片尺寸必须被拒绝")
            } catch (error: IllegalArgumentException) {
                assertTrue(error.message.orEmpty().contains("图片尺寸"))
            }
        }
    }

    @Test
    fun rejectsVisionImagesAbovePixelAllocationLimitWithoutIntegerOverflow() {
        try {
            validateAndroidVisionImageDimensions(4_097, 4_097)
            throw AssertionError("超过像素上限必须被拒绝")
        } catch (error: IllegalArgumentException) {
            assertTrue(error.message.orEmpty().contains("像素上限"))
        }
        try {
            validateAndroidVisionImageDimensions(Int.MAX_VALUE, Int.MAX_VALUE)
            throw AssertionError("乘法溢出尺寸必须被拒绝")
        } catch (error: IllegalArgumentException) {
            assertTrue(error.message.orEmpty().contains("像素上限"))
        }
    }


    @Test
    fun bitmapPairRecyclesFirstWhenSecondDecodeThrows() {
        val released = mutableListOf<String>()
        val failure = IllegalArgumentException("bad template")
        val result = runCatching {
            withVisionPair({ "source" }, { throw failure }, { released.add(it) }) { _, _ ->
                throw AssertionError("不得进入匹配")
            }
        }
        assertTrue(result.exceptionOrNull() === failure)
        assertEquals(listOf("source"), released)
    }

    @Test
    fun bitmapPairRecyclesBothOnMatchingFailureAndSuccess() {
        val released = mutableListOf<String>()
        val failure = IllegalStateException("matching failed")
        val result = runCatching {
            withVisionPair({ "source" }, { "target" }, { released.add(it) }) { _, _ ->
                throw failure
            }
        }
        assertTrue(result.exceptionOrNull() === failure)
        assertEquals(listOf("target", "source"), released)
        released.clear()
        assertEquals("source:target", withVisionPair(
            { "source" }, { "target" }, { released.add(it) },
        ) { a, b -> "$a:$b" })
        assertEquals(listOf("target", "source"), released)
    }

    @Test
    fun decodedDimensionsMustMatchHeaderAndPixelBudget() {
        validateDecodedVisionDimensions(4096, 4096, 4096, 4096)
        assertTrue(runCatching {
            validateDecodedVisionDimensions(3, 2, 2, 3)
        }.isFailure)
        assertTrue(runCatching {
            validateDecodedVisionDimensions(4097, 4096, 4097, 4096)
        }.isFailure)
    }
}


    @Test
    fun resultBudgetMeasuresUtf8RatherThanUtf16Characters() {
        val within = "中".repeat(AndroidVisionResultBudget.MAX_RESULT_BYTES / 3)
        assertEquals(within, AndroidVisionResultBudget.requireResultWithinBudget(within))
        val beyond = within + "中"
        assertThrows(IllegalArgumentException::class.java) {
            AndroidVisionResultBudget.requireResultWithinBudget(beyond)
        }
    }
