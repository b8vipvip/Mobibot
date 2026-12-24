package com.mobibot.android.capture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MediaProjectionCaptureServiceTest {
    @Test
    fun calculatesPaddedWidthForValidRgbaRows() {
        assertEquals(
            104,
            capturePaddedBitmapWidth(
                imageWidth = 100,
                imageHeight = 200,
                pixelStride = 4,
                rowStride = 416,
                bufferRemaining = 416 * 200,
            ),
        )
    }

    @Test
    fun acceptsTightlyPackedRgbaRows() {
        assertEquals(
            100,
            capturePaddedBitmapWidth(
                imageWidth = 100,
                imageHeight = 200,
                pixelStride = 4,
                rowStride = 400,
                bufferRemaining = 400 * 200,
            ),
        )
    }

    @Test
    fun rejectsNonRgbaPixelStride() {
        assertNull(capturePaddedBitmapWidth(100, 200, 3, 400, 80_000))
    }

    @Test
    fun rejectsRowStrideNotAlignedToPixelStride() {
        assertNull(capturePaddedBitmapWidth(100, 200, 4, 401, 80_200))
    }

    @Test
    fun rejectsRowsShorterThanImageWidth() {
        assertNull(capturePaddedBitmapWidth(100, 200, 4, 396, 79_200))
    }

    @Test
    fun rejectsTruncatedImagePlaneBuffer() {
        assertNull(capturePaddedBitmapWidth(100, 200, 4, 416, 83_199))
    }

    @Test
    fun rejectsInvalidDimensionsAndOverflowingBufferRequirements() {
        assertNull(capturePaddedBitmapWidth(0, 200, 4, 400, 80_000))
        assertNull(capturePaddedBitmapWidth(100, -1, 4, 400, 80_000))
        assertNull(capturePaddedBitmapWidth(1, Int.MAX_VALUE, 4, Int.MAX_VALUE - 3, Int.MAX_VALUE))
    }
}
