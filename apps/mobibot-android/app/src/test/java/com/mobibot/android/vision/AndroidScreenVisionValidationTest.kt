package com.mobibot.android.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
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
    fun regionBufferUsesOnlyRequestedPixelsAndPreservesScreenOffset() {
        val region = resolveAndroidVisionRegion(1080, 2400, 120, 340, 40, 25)
        assertEquals(120, region.left)
        assertEquals(340, region.top)
        assertEquals(40, region.width)
        assertEquals(25, region.height)
        assertEquals(1_000, region.pixelCount)
        assertEquals(120, region.screenX(0))
        assertEquals(159, region.screenX(39))
        assertEquals(340, region.screenY(0))
        assertEquals(364, region.screenY(24))
        assertThrows(IllegalArgumentException::class.java) { region.screenX(40) }
        assertThrows(IllegalArgumentException::class.java) { region.screenY(25) }
    }

    @Test
    fun fullScreenRegionAndBoundaryRegionsRemainValid() {
        val full = resolveAndroidVisionRegion(1080, 2400, -1, -1, -1, -1)
        assertEquals(1080 * 2400, full.pixelCount)
        val edge = resolveAndroidVisionRegion(100, 80, 90, 70, 10, 10)
        assertEquals(100, edge.pixelCount)
    }

    @Test
    fun rejectsPartialUnsetAndOverflowingVisionRegions() {
        listOf(
            intArrayOf(100, 80, -1, 0, -1, -1),
            intArrayOf(100, 80, 0, 0, 0, 1),
            intArrayOf(100, 80, 99, 79, 2, 1),
            intArrayOf(100, 80, Int.MAX_VALUE, 0, 1, 1),
        ).forEach { args ->
            assertThrows(IllegalArgumentException::class.java) {
                resolveAndroidVisionRegion(args[0], args[1], args[2], args[3], args[4], args[5])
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


    @Test
    fun resultBudgetMeasuresUtf8RatherThanUtf16Characters() {
        val within = "中".repeat(AndroidVisionResultBudget.MAX_RESULT_BYTES / 3)
        assertEquals(within, AndroidVisionResultBudget.requireResultWithinBudget(within))
        val beyond = within + "中"
        assertThrows(IllegalArgumentException::class.java) {
            AndroidVisionResultBudget.requireResultWithinBudget(beyond)
        }
    }

    @Test
    fun outstandingOcrLeaseBlocksOtherNativeVisionAllocations() {
        val lease = checkNotNull(AndroidVisionTaskGateOwner.gate.tryAcquire())
        try {
            val colorError = assertThrows(IllegalStateException::class.java) {
                AndroidScreenVision.findColor(invalidPng, 0, 0, 0, 0, 1)
            }
            assertTrue(colorError.message.orEmpty().contains("原生视觉任务"))
            val imageError = assertThrows(IllegalStateException::class.java) {
                AndroidScreenVision.findImage(invalidPng, invalidPng, 0.9, 1)
            }
            assertTrue(imageError.message.orEmpty().contains("原生视觉任务"))
        } finally {
            lease.close()
        }
    }

    @Test
    fun synchronousVisionLeaseIsReleasedAfterFailure() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScreenVision.findColor(invalidPng, 0, 0, 0, 0, 1)
        }
        val lease = checkNotNull(AndroidVisionTaskGateOwner.gate.tryAcquire())
        assertTrue(lease.close())
    }


    @Test
    fun outstandingVisionLeaseRejectsRequestsBeforeCapturingAnotherFrame() {
        val lease = checkNotNull(AndroidVisionTaskGateOwner.gate.tryAcquire())
        var captured = false
        try {
            assertThrows(IllegalStateException::class.java) {
                AndroidScreenVision.findColorCaptured(
                    { captured = true; invalidPng },
                    0, 0, 0, 0, 1, -1, -1, -1, -1, "channel",
                )
            }
            assertFalse(captured)
            assertThrows(IllegalStateException::class.java) {
                AndroidScreenVision.findImageCaptured(
                    { captured = true; invalidPng },
                    invalidPng, 0.9, 1, -1, -1, -1, -1, listOf(1.0),
                )
            }
            assertFalse(captured)
        } finally {
            lease.close()
        }
    }

}
