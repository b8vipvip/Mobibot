package com.mobibot.android.accessibility

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AccessibilitySemanticEventSourceTest {
    private fun event() = AccessibilitySemanticEvent(
        action = "view_clicked",
        packageName = "example.app",
        viewBounds = AccessibilityViewBounds(10, 20, 110, 70),
        scrollX = null,
        scrollY = null,
        maxScrollX = null,
        maxScrollY = null,
        elapsedRealtimeNanos = 123456L,
    )

    @Test
    fun declaresEstimatedSemanticCoordinatesAndNonReplayableSource() {
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = {},
            setServiceLifecycleListener = {},
        )
        assertEquals("accessibility_semantic", source.descriptor.id)
        assertEquals(
            "estimated_view_bounds_or_semantic_only",
            source.descriptor.coordinatePrecision,
        )
        assertFalse(source.descriptor.replayable)
    }

    @Test
    fun capturesOnlyDuringExplicitSessionAndAddsDeviceContext() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = { assertEquals("android-local", it) },
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = {},
        )

        source.start("android-local")
        assertTrue(source.isRecording())
        assertNotNull(listener)
        listener?.invoke(event())

        val payload = JSONObject(source.stop())
        assertFalse(source.isRecording())
        assertNull(listener)
        assertEquals("accessibility_semantic", payload.getString("source"))
        val row = payload.getJSONArray("events").getJSONObject(0)
        assertEquals("android-local", row.getString("device_serial"))
        assertEquals(1080, row.getInt("screen_width"))
        assertEquals(2400, row.getInt("screen_height"))
        assertEquals("portrait", row.getString("orientation"))
        assertEquals("estimated", row.getString("confidence"))
        assertEquals("view_bounds", row.getString("coordinate_kind"))
    }

    @Test
    fun clearDetachesListenerAndDiscardsBufferedEvents() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(2400, 1080) },
            setListener = { listener = it },
            setServiceLifecycleListener = {},
        )
        source.start("device-2")
        listener?.invoke(event())
        source.clear()

        assertFalse(source.isRecording())
        assertNull(listener)
        val empty = JSONObject(source.stop())
        assertEquals(0, empty.getJSONArray("events").length())
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsBlankDeviceSerial() {
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = {},
            setServiceLifecycleListener = {},
        )
        source.start(" ")
    }

    @Test
    fun exportsSemanticOnlyEventWithoutInventingCoordinates() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = {},
        )
        source.start("device-3")
        listener?.invoke(event().copy(viewBounds = null))
        val payload = JSONObject(source.stop())
        val row = payload.getJSONArray("events").getJSONObject(0)
        assertEquals("none", row.getString("coordinate_kind"))
        assertEquals("semantic_only", row.getString("confidence"))
        assertFalse(row.has("view_bounds"))
    }

    @Test
    fun serviceRevocationStopsRecordingAndDetachesEventListener() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        var lifecycleListener: ((Boolean) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = { lifecycleListener = it },
        )

        source.start("device-revoked")
        assertTrue(source.isRecording())
        listener?.invoke(event())

        lifecycleListener?.invoke(false)

        assertFalse(source.isRecording())
        assertNull(listener)
        val payload = JSONObject(source.stop())
        assertEquals(1, payload.getJSONArray("events").length())
        assertNull(lifecycleListener)
    }

}
