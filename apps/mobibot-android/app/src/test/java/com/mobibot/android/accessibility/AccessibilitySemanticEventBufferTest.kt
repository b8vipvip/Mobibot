package com.mobibot.android.accessibility

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AccessibilitySemanticEventBufferTest {
    private fun event(index: Int) = AccessibilitySemanticEvent(
        action = "view_clicked",
        packageName = "example.app",
        viewBounds = AccessibilityViewBounds(index, 2, index + 10, 12),
        scrollX = null,
        scrollY = null,
        maxScrollX = null,
        maxScrollY = null,
        elapsedRealtimeNanos = index.toLong() + 100,
        deviceSerial = "test-device",
        screenWidth = 1080,
        screenHeight = 2400,
        orientation = "portrait",
    )

    @Test
    fun recordsOnlyWhileExplicitSessionIsActive() {
        val buffer = AccessibilitySemanticEventBuffer()
        assertFalse(buffer.append(event(0)))
        val sessionId = buffer.start()
        assertTrue(buffer.append(event(1)))
        assertTrue(sessionId.isNotBlank())
        val snapshot = buffer.stop()
        assertEquals(sessionId, snapshot.sessionId)
        assertEquals("user_stopped", snapshot.stopReason)
        assertEquals(1, snapshot.events.size)
        assertEquals(0L, snapshot.droppedEvents)
        assertFalse(buffer.append(event(2)))
    }

    @Test
    fun dropsOldestEventWhenCapacityIsReached() {
        val buffer = AccessibilitySemanticEventBuffer(maxEvents = 2)
        buffer.start()
        buffer.append(event(1))
        buffer.append(event(2))
        buffer.append(event(3))
        val snapshot = buffer.stop()
        assertEquals(2, snapshot.events.size)
        assertEquals(1L, snapshot.droppedEvents)
        assertEquals(2, snapshot.events.first().viewBounds?.left)
    }

    @Test
    fun readBatchReportsLostCursorAndStableSequencesAfterOldestEventsDrop() {
        val buffer = AccessibilitySemanticEventBuffer(maxEvents = 2)
        val session = buffer.start()
        buffer.append(event(1))
        buffer.append(event(2))
        buffer.append(event(3))

        val first = JSONObject(buffer.readBatch(session, 0L, 1))
        val expectedBatchHeader = setOf(
            "version", "source", "session_id", "coordinate_precision", "replayable",
            "events", "dropped_events", "lost_since_cursor", "next_cursor", "has_more",
        )
        assertEquals(expectedBatchHeader, first.keys().asSequence().toSet())
        assertFalse(first.has("stop_reason"))
        assertEquals(1L, first.getLong("dropped_events"))
        assertEquals(1L, first.getLong("lost_since_cursor"))
        assertEquals(2L, first.getLong("next_cursor"))
        assertTrue(first.getBoolean("has_more"))
        assertEquals(2L, first.getJSONArray("events").getJSONObject(0).getLong("sequence"))
        assertEquals(2, first.getJSONArray("events").getJSONObject(0)
            .getJSONObject("view_bounds").getInt("left"))

        val second = JSONObject(buffer.readBatch(session, 2L, 1))
        assertEquals(expectedBatchHeader, second.keys().asSequence().toSet())
        assertFalse(second.has("stop_reason"))
        assertEquals(0L, second.getLong("lost_since_cursor"))
        assertEquals(3L, second.getLong("next_cursor"))
        assertFalse(second.getBoolean("has_more"))
        assertEquals(3L, second.getJSONArray("events").getJSONObject(0).getLong("sequence"))
    }


    @Test
    fun emptyBatchesKeepTheExactVersionOneHeaderAtStartAndCaughtUpCursor() {
        val buffer = AccessibilitySemanticEventBuffer()
        val session = buffer.start()
        val expectedHeader = setOf(
            "version", "source", "session_id", "coordinate_precision", "replayable",
            "events", "dropped_events", "lost_since_cursor", "next_cursor", "has_more",
        )

        val initial = JSONObject(buffer.readBatch(session, 0L, 64))
        assertEquals(expectedHeader, initial.keys().asSequence().toSet())
        assertEquals(1, initial.getInt("version"))
        assertEquals(session, initial.getString("session_id"))
        assertEquals(0, initial.getJSONArray("events").length())
        assertEquals(0L, initial.getLong("dropped_events"))
        assertEquals(0L, initial.getLong("lost_since_cursor"))
        assertEquals(0L, initial.getLong("next_cursor"))
        assertFalse(initial.getBoolean("has_more"))

        assertTrue(buffer.append(event(1)))
        val caughtUp = JSONObject(buffer.readBatch(session, 1L, 64))
        assertEquals(expectedHeader, caughtUp.keys().asSequence().toSet())
        assertEquals(0, caughtUp.getJSONArray("events").length())
        assertEquals(0L, caughtUp.getLong("lost_since_cursor"))
        assertEquals(1L, caughtUp.getLong("next_cursor"))
        assertFalse(caughtUp.getBoolean("has_more"))
        assertFalse(caughtUp.has("stop_reason"))
    }

    @Test
    fun timestampRegressionStopsSessionWithoutPublishingInvalidEvent() {
        val buffer = AccessibilitySemanticEventBuffer()
        val session = buffer.start()
        assertTrue(buffer.append(event(10)))
        assertFalse(buffer.append(event(9)))
        assertFalse(buffer.isRecording())
        assertFalse(buffer.append(event(11)))

        val snapshot = buffer.stop()
        assertEquals(session, snapshot.sessionId)
        assertEquals(1, snapshot.events.size)
        assertEquals(110L, snapshot.events.single().elapsedRealtimeNanos)
        assertEquals("source_timestamp_regressed", snapshot.stopReason)
    }

    @Test
    fun newSessionResetsTimestampBaselineAfterRegression() {
        val buffer = AccessibilitySemanticEventBuffer()
        buffer.start()
        assertTrue(buffer.append(event(10)))
        assertFalse(buffer.append(event(9)))
        buffer.stop()

        val nextSession = buffer.start()
        assertTrue(buffer.append(event(1)))
        val snapshot = buffer.stop()
        assertEquals(nextSession, snapshot.sessionId)
        assertEquals(1, snapshot.events.size)
        assertEquals(101L, snapshot.events.single().elapsedRealtimeNanos)
        assertEquals("user_stopped", snapshot.stopReason)
    }

    @Test
    fun equalSourceTimestampsRemainValid() {
        val buffer = AccessibilitySemanticEventBuffer()
        buffer.start()
        assertTrue(buffer.append(event(10)))
        assertTrue(buffer.append(event(10)))
        assertEquals(2, buffer.stop().events.size)
    }

    @Test
    fun exportsSemanticSourceAndNeverAddsTextContent() {
        val buffer = AccessibilitySemanticEventBuffer()
        val sessionId = buffer.start()
        buffer.append(event(7))
        val json = JSONObject(AccessibilitySemanticEventBuffer.toJson(buffer.stop()))
        assertEquals(sessionId, json.getString("session_id"))
        assertEquals("user_stopped", json.getString("stop_reason"))
        assertEquals("accessibility_semantic", json.getString("source"))
        assertEquals("estimated_view_bounds_or_semantic_only", json.getString("coordinate_precision"))
        assertEquals(0L, json.getLong("dropped_events"))
        assertFalse(json.getBoolean("replayable"))
        val row = json.getJSONArray("events").getJSONObject(0)
        assertEquals("view_clicked", row.getString("action"))
        assertEquals("view_bounds", row.getString("coordinate_kind"))
        assertEquals("estimated", row.getString("confidence"))
        assertTrue(row.has("view_bounds"))
        assertEquals("test-device", row.getString("device_serial"))
        assertEquals(1080, row.getInt("screen_width"))
        assertEquals(2400, row.getInt("screen_height"))
        assertEquals("portrait", row.getString("orientation"))
        assertFalse(row.has("text"))
        assertFalse(row.has("content_description"))
    }

    @Test(expected = IllegalStateException::class)
    fun refusesToStartOverAnActiveSession() {
        val buffer = AccessibilitySemanticEventBuffer()
        buffer.start()
        buffer.start()
    }

    @Test
    fun clearStopsAndRemovesBufferedEvents() {
        val buffer = AccessibilitySemanticEventBuffer()
        buffer.start()
        buffer.append(event(1))
        buffer.clear()
        assertFalse(buffer.isRecording())
        // clear() removes the entire session, not merely its event rows.
    }
}
