package com.mobibot.android.runtime

import java.util.Base64
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidPreviewFrameContractTest {
    @Test
    fun checksBase64BeforeDecodeAndExactByteLength() {
        val bytes = byteArrayOf(0xff.toByte(), 0xd8.toByte(), 1, 2, 0xff.toByte(), 0xd9.toByte())
        val encoded = Base64.getEncoder().encodeToString(bytes)
        assertEquals(bytes.size, AndroidPreviewFrameContract.decodedLength(encoded))
        AndroidPreviewFrameContract.requireJpeg(bytes, bytes.size)
        assertThrows(IllegalArgumentException::class.java) {
            AndroidPreviewFrameContract.requireJpeg(bytes, bytes.size + 1)
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidPreviewFrameContract.requireJpeg(ByteArray(8), 8)
        }
        listOf(
            "", "A", "AAAA AAA", "A=AAAAAA", "AAAAA===",
            "AAAAAAB=", // non-zero low two bits before one padding character
            "AAAAAAAAAB==", // non-zero low four bits before two padding characters
            "A".repeat(6 * 1024 * 1024),
        ).forEach {
            assertThrows(IllegalArgumentException::class.java) {
                AndroidPreviewFrameContract.decodedLength(it)
            }
        }
    }

    @Test
    fun acceptsCanonicalBase64AtTheFourMiBPayloadBoundary() {
        val maximum = ByteArray(4 * 1024 * 1024)
        val encoded = Base64.getEncoder().encodeToString(maximum)
        assertEquals(maximum.size, AndroidPreviewFrameContract.decodedLength(encoded))
    }

    @Test
    fun enforcesNativePreviewDimensionsAndMimeType() {
        AndroidPreviewFrameContract.requireDimensions(720, 401, "image/jpeg")
        AndroidPreviewFrameContract.requireDimensions(1, 1, "image/jpeg")
        for ((width, height, mime) in listOf(
            Triple(721, 1, "image/jpeg"), Triple(1, 721, "image/jpeg"),
            Triple(0, 1, "image/jpeg"), Triple(720, 720, "image/png"),
            Triple(720, 720, null),
        )) {
            assertThrows(IllegalArgumentException::class.java) {
                AndroidPreviewFrameContract.requireDimensions(width, height, mime)
            }
        }
    }
}
