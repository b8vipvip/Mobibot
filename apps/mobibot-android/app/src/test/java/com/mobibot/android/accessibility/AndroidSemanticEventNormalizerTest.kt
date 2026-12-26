package com.mobibot.android.accessibility

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidSemanticEventNormalizerTest {
    private fun event(
        packageName: String? = "example.app",
        action: String = "view_clicked",
        bounds: AccessibilityViewBounds? = AccessibilityViewBounds(10, 20, 110, 70),
        timestamp: Long = 123L,
        scrollX: Int? = null,
        scrollY: Int? = null,
        maxScrollX: Int? = null,
        maxScrollY: Int? = null,
    ) = AccessibilitySemanticEvent(
        action = action,
        packageName = packageName,
        viewBounds = bounds,
        scrollX = scrollX,
        scrollY = scrollY,
        maxScrollX = maxScrollX,
        maxScrollY = maxScrollY,
        elapsedRealtimeNanos = timestamp,
    )

    private fun normalize(value: AccessibilitySemanticEvent) =
        AndroidSemanticEventNormalizer.normalize(
            value, "android-local", 1080, 2400, "portrait",
        )

    @Test
    fun acceptsBoundedPrintableAdbSerialsAndRejectsWhitespaceControlsOrOversize() {
        assertTrue(isSupportedSemanticDeviceSerial("emulator-5554"))
        assertTrue(isSupportedSemanticDeviceSerial("192.168.1.20:5555"))
        assertTrue(isSupportedSemanticDeviceSerial("A".repeat(256)))
        listOf("", " ", "device serial", "device\\tserial", "device\\nserial", "device\\u0000serial", "A".repeat(257), "设备-01").forEach { serial ->
            assertEquals(false, isSupportedSemanticDeviceSerial(serial))
            assertNull(AndroidSemanticEventNormalizer.normalize(event(), serial, 1080, 2400, "portrait"))
        }
    }

    @Test
    fun bindsValidatedPackageAndCurrentScreenIdentity() {
        val normalized = normalize(event())!!
        assertEquals("example.app", normalized.packageName)
        assertEquals("android-local", normalized.deviceSerial)
        assertEquals(1080, normalized.screenWidth)
        assertEquals(2400, normalized.screenHeight)
        assertEquals("portrait", normalized.orientation)
        assertEquals(AccessibilityViewBounds(10, 20, 110, 70), normalized.viewBounds)
    }

    @Test
    fun rejectsMissingMalformedOrOversizedPackageNames() {
        listOf<String?>(null, "", "example app", ".example", "example.", "example..app",
            "example/app", "a".repeat(256)).forEach { name ->
            assertNull(normalize(event(packageName = name)))
        }
        assertNotNull(normalize(event(packageName = "org.example_app.client2")))
    }

    @Test
    fun rejectsUnknownActionsAndInvalidMonotonicTimestamps() {
        assertNull(normalize(event(action = "unknown_action")))
        assertNull(normalize(event(timestamp = -1L)))
        assertNotNull(normalize(event(timestamp = 0L)))
    }

    @Test
    fun outOfScreenOrInvertedBoundsBecomeSemanticOnlyWithoutInventingCoordinates() {
        val invalid = listOf(
            AccessibilityViewBounds(-1, 0, 10, 10),
            AccessibilityViewBounds(0, -1, 10, 10),
            AccessibilityViewBounds(20, 10, 10, 20),
            AccessibilityViewBounds(0, 0, 1081, 10),
            AccessibilityViewBounds(0, 0, 10, 2401),
        )
        invalid.forEach { bounds ->
            val normalized = normalize(event(bounds = bounds))!!
            assertNull(normalized.viewBounds)
        }
        assertTrue(normalize(event(bounds = null))!!.viewBounds == null)
    }

    @Test
    fun omitsNegativeOptionalScrollFactsButKeepsValidValues() {
        val normalized = normalize(
            event(scrollX = -1, scrollY = 12, maxScrollX = -2, maxScrollY = 500),
        )!!
        assertNull(normalized.scrollX)
        assertEquals(12, normalized.scrollY)
        assertNull(normalized.maxScrollX)
        assertEquals(500, normalized.maxScrollY)
    }

    @Test
    fun refusesInvalidDeviceOrDisplayIdentity() {
        assertNull(AndroidSemanticEventNormalizer.normalize(event(), " ", 1080, 2400, "portrait"))
        assertNull(AndroidSemanticEventNormalizer.normalize(event(), "device", 0, 2400, "portrait"))
        assertNull(AndroidSemanticEventNormalizer.normalize(event(), "device", 1080, -1, "portrait"))
        assertNull(AndroidSemanticEventNormalizer.normalize(event(), "device", 1080, 2400, "unknown"))
    }
}
