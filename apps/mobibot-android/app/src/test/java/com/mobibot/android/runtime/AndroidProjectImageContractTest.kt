package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidProjectImageContractTest {
    @Test
    fun importUsesVisionPixelBudgetWhileLegacyPreviewRemainsBounded() {
        AndroidProjectImageContract.validate(4096, 4096, "image/png", ".png", true)
        assertTrue(runCatching {
            AndroidProjectImageContract.validate(4097, 4096, "image/png", ".png", true)
        }.isFailure)
        assertEquals(4, AndroidProjectImageContract.validate(
            4097, 4096, "image/png", ".png", false,
        ).sampleSize)
        assertTrue(runCatching {
            AndroidProjectImageContract.validate(Int.MAX_VALUE, Int.MAX_VALUE, "image/png", ".png", false)
        }.isFailure)
    }

    @Test
    fun oddDimensionsHaveCeilingBoundAndDecodeIdentity() {
        val bounds = AndroidProjectImageContract.validate(2401, 2399, "image/jpeg", ".jpg", true)
        assertEquals(4, bounds.sampleSize)
        bounds.requireDecoded(600, 599)
        bounds.requireDecoded(601, 600)
        assertTrue(runCatching { bounds.requireDecoded(1201, 599) }.isFailure)
        assertTrue(runCatching { bounds.requireDecoded(600, 601) }.isFailure)
        val tiny = AndroidProjectImageContract.validate(1, 3000, "image/webp", ".webp", true)
        tiny.requireDecoded(1, 750)
    }

    @Test
    fun mimeAndExtensionMustAgree() {
        AndroidProjectImageContract.validate(3, 2, "image/x-ms-bmp", ".bmp", true)
        assertTrue(runCatching {
            AndroidProjectImageContract.validate(3, 2, "image/jpeg", ".png", true)
        }.isFailure)
        assertTrue(runCatching {
            AndroidProjectImageContract.validate(3, 2, null, ".png", true)
        }.isFailure)
    }
}
