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
    @Test
    fun acceptsSupportedScreenCaptureDimensions() {
        assertEquals(true, isSupportedCaptureDimensions(4_096, 4_096))
        assertEquals(true, isSupportedCaptureDimensions(1080, 2400))
    }

    @Test
    fun rejectsInvalidOrOversizedScreenCaptureDimensionsWithoutOverflow() {
        assertEquals(false, isSupportedCaptureDimensions(0, 100))
        assertEquals(false, isSupportedCaptureDimensions(100, 0))
        assertEquals(false, isSupportedCaptureDimensions(-1, 100))
        assertEquals(false, isSupportedCaptureDimensions(4_097, 4_097))
        assertEquals(false, isSupportedCaptureDimensions(Int.MAX_VALUE, Int.MAX_VALUE))
    }

    @Test
    fun rejectsRowPaddingThatWouldExceedBitmapAllocationLimit() {
        val width = 4_096
        val height = 4_096
        val rowStride = (width + 1) * 4
        assertNull(
            capturePaddedBitmapWidth(
                imageWidth = width,
                imageHeight = height,
                pixelStride = 4,
                rowStride = rowStride,
                bufferRemaining = rowStride * height,
            ),
        )
    }


    @Test
    fun acceptsOnlyFramesMatchingCurrentCaptureSurfaceDimensions() {
        assertEquals(true, isCurrentCaptureFrame(1080, 2400, 1080, 2400))
        assertEquals(true, isCurrentCaptureFrame(2400, 1080, 2400, 1080))
    }

    @Test
    fun rejectsQueuedFramesFromPreviousDisplayOrientation() {
        assertEquals(false, isCurrentCaptureFrame(1080, 2400, 2400, 1080))
        assertEquals(false, isCurrentCaptureFrame(2400, 1080, 1080, 2400))
    }

    @Test
    fun rejectsInvalidFrameOrCaptureDimensions() {
        assertEquals(false, isCurrentCaptureFrame(0, 2400, 1080, 2400))
        assertEquals(false, isCurrentCaptureFrame(1080, -1, 1080, 2400))
        assertEquals(false, isCurrentCaptureFrame(1080, 2400, 0, 2400))
    }


    @Test
    fun previewFramesAreDownscaledTo720PixelsWithoutChangingAspectRatio() {
        assertEquals(324 to 720, previewFrameDimensions(1080, 2400))
        assertEquals(720 to 405, previewFrameDimensions(1920, 1080))
    }

    @Test
    fun previewFramesAlreadyWithinLimitAreNotUpscaled() {
        assertEquals(360 to 600, previewFrameDimensions(360, 600))
        assertEquals(720 to 720, previewFrameDimensions(720, 720))
    }

    @Test
    fun previewFrameDimensionsRejectInvalidSizesAndLimits() {
        assertNull(previewFrameDimensions(0, 1080))
        assertNull(previewFrameDimensions(1920, -1))
        assertNull(previewFrameDimensions(1920, 1080, maxDimension = 0))
    }

}
