package com.mobibot.android.vision

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidTextRecognitionTest {
    @Test
    fun fullScreenRegionUsesEntireImage() {
        assertArrayEquals(
            intArrayOf(0, 0, 1080, 2400),
            AndroidTextRecognition.resolveRegion(1080, 2400, -1, -1, -1, -1),
        )
    }

    @Test
    fun validRegionIsPreservedInScreenshotCoordinates() {
        assertArrayEquals(
            intArrayOf(100, 200, 300, 400),
            AndroidTextRecognition.resolveRegion(1080, 2400, 100, 200, 300, 400),
        )
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsNegativeRegionOrigin() {
        AndroidTextRecognition.resolveRegion(1080, 2400, -2, 0, 100, 100)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsRegionOutsideScreenshot() {
        AndroidTextRecognition.resolveRegion(1080, 2400, 1070, 0, 20, 10)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsPartialRegionArguments() {
        AndroidTextRecognition.resolveRegion(1080, 2400, 0, 0, -1, -1)
    }

    @Test
    fun validNativeLineRetainsExactCropCoordinates() {
        assertArrayEquals(
            intArrayOf(3, 4, 7, 8),
            AndroidTextRecognition.requireLocalLineBounds(3, 4, 10, 12, 10, 12),
        )
    }

    @Test
    fun invalidNativeLineFailsClosedInsteadOfInventingCoordinates() {
        for (bounds in listOf(
            intArrayOf(-1, 0, 2, 3),
            intArrayOf(0, 0, 11, 3),
            intArrayOf(0, 0, 0, 3),
            intArrayOf(Int.MIN_VALUE, 0, Int.MAX_VALUE, 3),
        )) {
            assertThrows(IllegalArgumentException::class.java) {
                AndroidTextRecognition.requireLocalLineBounds(
                    bounds[0], bounds[1], bounds[2], bounds[3], 10, 10,
                )
            }
        }
    }
}


    @Test
    fun ocrTextBudgetCountsUtf8BytesAndRejectsOversizedLines() {
        assertEquals(6, AndroidVisionResultBudget.addOcrText("中文", 0))
        assertEquals(12, AndroidVisionResultBudget.addOcrText("中文", 6))
        assertThrows(IllegalArgumentException::class.java) {
            AndroidVisionResultBudget.addOcrText("x".repeat(4_097), 0)
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidVisionResultBudget.addOcrText("中".repeat(4_096), 61_440)
        }
        assertEquals(
            65_536,
            AndroidVisionResultBudget.addOcrText("x".repeat(4_096), 61_440),
        )
        assertThrows(IllegalArgumentException::class.java) {
            AndroidVisionResultBudget.addOcrText("x", 65_536)
        }
    }

    @Test
    fun visionJsonPayloadMustFitBridgeByteBudget() {
        val payload = "{\"text\":\"中文\"}"
        assertEquals(payload, AndroidVisionResultBudget.requireResultWithinBudget(payload))
        assertThrows(IllegalArgumentException::class.java) {
            AndroidVisionResultBudget.requireResultWithinBudget("中".repeat(174_763))
        }
    }
