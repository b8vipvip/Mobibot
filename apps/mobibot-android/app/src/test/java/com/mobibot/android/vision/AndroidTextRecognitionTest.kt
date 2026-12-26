package com.mobibot.android.vision

import org.junit.Assert.assertArrayEquals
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
