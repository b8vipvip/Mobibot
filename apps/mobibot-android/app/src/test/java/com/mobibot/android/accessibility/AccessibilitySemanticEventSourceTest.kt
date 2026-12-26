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
        assertEquals("user_stopped", payload.getString("stop_reason"))
        assertTrue(payload.getString("session_id").isNotBlank())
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
        assertTrue(!source.isRecording())
    }

    @Test
    fun rejectsMalformedDeviceIdentityBeforeRequestingAccessibilityAuthorization() {
        var readinessChecks = 0
        val source = AccessibilitySemanticEventSource(
            ensureReady = { readinessChecks++ },
            screenSize = { intArrayOf(1080, 2400) },
            setListener = {},
            setServiceLifecycleListener = {},
        )
        listOf("device serial", "device\\nserial", "A".repeat(257), "设备-01").forEach { serial ->
            org.junit.Assert.assertThrows(IllegalArgumentException::class.java) { source.start(serial) }
        }
        assertEquals(0, readinessChecks)
        assertFalse(source.isRecording())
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
        assertEquals("accessibility_service_revoked", payload.getString("stop_reason"))
        assertNull(lifecycleListener)
    }


    @Test
    fun screenRotationStopsSessionAndNeverMixesCoordinateSpaces() {
        var currentSize = intArrayOf(1080, 2400)
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        var lifecycleListener: ((Boolean) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { currentSize },
            setListener = { listener = it },
            setServiceLifecycleListener = { lifecycleListener = it },
        )

        source.start("device-rotation")
        listener?.invoke(event())
        currentSize = intArrayOf(2400, 1080)
        listener?.invoke(event())

        assertFalse(source.isRecording())
        assertNull(listener)
        assertNull(lifecycleListener)
        val payload = JSONObject(source.stop())
        assertEquals("screen_configuration_changed", payload.getString("stop_reason"))
        val events = payload.getJSONArray("events")
        assertEquals(1, events.length())
        assertEquals(1080, events.getJSONObject(0).getInt("screen_width"))
        assertEquals(2400, events.getJSONObject(0).getInt("screen_height"))
    }

    @Test(expected = IllegalStateException::class)
    fun refusesConcurrentStartWithoutOverwritingExistingSession() {
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = {},
            setServiceLifecycleListener = {},
        )
        source.start("device-1")
        source.start("device-2")
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsInvalidInitialScreenDimensions() {
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(0, 0) },
            setListener = {},
            setServiceLifecycleListener = {},
        )
        source.start("device-invalid")
    }


    @Test
    fun readsBoundedPagesAndRejectsStaleCallbacks() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        var lifecycle: ((Boolean) -> Unit)? = null
        var interruption: (() -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = { lifecycle = it },
            setServiceInterruptionListener = { interruption = it },
            buffer = AccessibilitySemanticEventBuffer(2),
        )
        source.start("a")
        val id = source.activeSessionId()!!
        val emit = listener!!
        val revoke = lifecycle!!
        val interrupt = interruption!!
        repeat(3) { emit(event()) }
        fun read(cursor: Long) = JSONObject(source.readBatch("a", id, cursor, 1))
        val first = read(0)
        assertEquals(1, first.getInt("lost_since_cursor"))
        assertEquals(2, first.getInt("next_cursor"))
        assertTrue(first.getBoolean("has_more"))
        assertFalse(first.getBoolean("replayable"))
        assertEquals(2, read(0).getJSONArray("events").getJSONObject(0).getInt("sequence"))
        assertFalse(read(2).getBoolean("has_more"))
        assertEquals(0, read(3).getJSONArray("events").length())
        assertTrue(runCatching { read(4) }.isFailure)
        assertTrue(runCatching { source.readBatch("b", id, 0, 1) }.isFailure)
        assertTrue(runCatching { source.readBatch("a", id, 0, 129) }.isFailure)
        revoke(false)
        assertTrue(runCatching { read(0) }.isFailure)
        source.start("a")
        interrupt()
        emit(event())
        revoke(false)
        assertTrue(source.isRecording())
        assertTrue(runCatching { read(0) }.isFailure)
        assertEquals(0, JSONObject(source.stop()).getJSONArray("events").length())
    }
    @Test
    fun serviceInterruptionStopsRecordingAndDetachesAllListeners() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        var lifecycleListener: ((Boolean) -> Unit)? = null
        var interruptionListener: (() -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = { lifecycleListener = it },
            setServiceInterruptionListener = { interruptionListener = it },
        )

        source.start("device-interrupted")
        listener?.invoke(event())
        interruptionListener?.invoke()

        assertFalse(source.isRecording())
        assertNull(listener)
        assertNull(lifecycleListener)
        assertNull(interruptionListener)
        val payload = JSONObject(source.stop())
        assertEquals("accessibility_service_interrupted", payload.getString("stop_reason"))
        assertEquals(1, payload.getJSONArray("events").length())
    }

    @Test
    fun lifecycleStopOnlyStopsItsOwnedSessionAndRejectsLateCallbacks() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = {},
            setServiceInterruptionListener = {},
        )
        val first = source.startOwned("a")
        val late = listener!!
        late(event())
        assertTrue(source.stopIfOwned(first, "activity_destroyed"))
        late(event())
        assertFalse(source.isRecording())
        val stopped = JSONObject(source.stopOwned(first))
        assertEquals("activity_destroyed", stopped.getString("stop_reason"))
        assertEquals(1, stopped.getJSONArray("events").length())

        val replacement = source.startOwned("a")
        assertFalse(source.stopIfOwned(first, "activity_destroyed"))
        assertTrue(runCatching { source.stopOwned(first) }.isFailure)
        assertTrue(source.isRecording())
        assertTrue(source.stopIfOwned(replacement, "activity_destroyed"))
    }

    @Test
    fun listenerInstallFailureDoesNotLeaveAnInvisibleRecording() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = { if (it != null) error("install failed") },
            setServiceInterruptionListener = {},
        )
        assertTrue(runCatching { source.startOwned("a") }.isFailure)
        assertFalse(source.isRecording())
        assertNull(listener)
    }

    @Test
    fun failedListenerDetachStillInvalidatesSessionAndDropsLateEvents() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        var failDetach = false
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = {
                if (it == null && failDetach) error("detach failed")
                listener = it
            },
            setServiceLifecycleListener = {},
            setServiceInterruptionListener = {},
        )
        val owner = source.startOwned("a")
        val late = listener!!
        late(event())
        failDetach = true
        assertTrue(runCatching { source.stopIfOwned(owner, "activity_destroyed") }.isFailure)
        assertFalse(source.isRecording())
        late(event())
        failDetach = false
        assertEquals(1, JSONObject(source.stopOwned(owner)).getJSONArray("events").length())
    }
    @Test
    fun synchronousRevocationDuringRegistrationCannotReportRecordingStarted() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = { it?.invoke(false) },
            setServiceInterruptionListener = {},
        )
        assertTrue(runCatching { source.startOwned("a") }.isFailure)
        assertFalse(source.isRecording())
        assertNull(listener)
    }

    @Test
    fun revocationImmediatelyNotifiesExactRegisteredSessionOnce() {
        var lifecycle: ((Boolean) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = {},
            setServiceLifecycleListener = { lifecycle = it },
            setServiceInterruptionListener = {},
        )
        val first = source.startOwned("android-local")
        var closed = 0
        val old = source.observeTermination(first) {
            assertNull(source.activeSessionId())
            closed++
        }!!
        val oldLifecycle = lifecycle!!
        oldLifecycle(false)
        assertEquals(1, closed)
        assertNull(source.observeTermination(first) { error("stopped session") })
        source.stopOwned(first)
        assertEquals(1, closed)

        val second = source.startOwned("android-local")
        var nextClosed = 0
        val next = source.observeTermination(second) { nextClosed++ }!!
        old.close()
        oldLifecycle(false)
        assertEquals(0, nextClosed)
        assertTrue(source.isRecording())
        next.close()
        assertTrue(source.isRecording())
        source.clear()
        assertEquals(0, nextClosed)
    }

    @Test
    fun sourceTimestampRegressionInvalidatesOwnerAndNotifiesSharingReaders() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        var lifecycle: ((Boolean) -> Unit)? = null
        var interruption: (() -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = { lifecycle = it },
            setServiceInterruptionListener = { interruption = it },
        )
        val owner = source.startOwned("android-local")
        val emit = listener!!
        var notifications = 0
        source.observeTermination(owner) {
            assertNull(source.activeSessionId())
            notifications++
        }

        emit(event().copy(elapsedRealtimeNanos = 200L))
        emit(event().copy(elapsedRealtimeNanos = 199L))
        emit(event().copy(elapsedRealtimeNanos = 201L))

        assertFalse(source.isRecording())
        assertNull(source.activeSessionId())
        assertNull(listener)
        assertNull(lifecycle)
        assertNull(interruption)
        assertEquals(1, notifications)
        assertNull(source.observeTermination(owner) { error("stopped session") })

        val snapshot = JSONObject(source.stopOwned(owner))
        assertEquals("source_timestamp_regressed", snapshot.getString("stop_reason"))
        assertEquals(1, snapshot.getJSONArray("events").length())
        assertEquals(1, notifications)
    }

    @Test
    fun nativeSourceDropsInvalidPackageAndDowngradesOutOfBoundsViewToSemanticOnly() {
        var listener: ((AccessibilitySemanticEvent) -> Unit)? = null
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { listener = it },
            setServiceLifecycleListener = {},
            setServiceInterruptionListener = {},
        )
        source.start("device-contract")
        listener?.invoke(event().copy(packageName = null))
        listener?.invoke(event().copy(packageName = "not a package"))
        listener?.invoke(event().copy(viewBounds = AccessibilityViewBounds(0, 0, 1081, 20)))
        val payload = JSONObject(source.stop())
        val rows = payload.getJSONArray("events")
        assertEquals(1, rows.length())
        assertEquals("example.app", rows.getJSONObject(0).getString("package_name"))
        assertEquals("none", rows.getJSONObject(0).getString("coordinate_kind"))
        assertFalse(rows.getJSONObject(0).has("view_bounds"))
    }

    @Test
    fun explicitClearAndListenerDetachFailureStillCloseSharingObservers() {
        var failDetach = false
        val source = AccessibilitySemanticEventSource(
            ensureReady = {},
            screenSize = { intArrayOf(1080, 2400) },
            setListener = { if (it == null && failDetach) error("detach failed") },
            setServiceLifecycleListener = {},
            setServiceInterruptionListener = {},
        )
        val id = source.startOwned("android-local")
        var notified = false
        source.observeTermination(id) { error("one observer failed") }
        source.observeTermination(id) { notified = true }
        failDetach = true
        assertTrue(runCatching { source.stopIfOwned(id, "activity_destroyed") }.isFailure)
        assertTrue(notified)
        assertFalse(source.isRecording())
        failDetach = false
        val next = source.startOwned("android-local")
        var cleared = false
        source.observeTermination(next) { cleared = true }
        source.clear()
        assertTrue(cleared)
    }

}
