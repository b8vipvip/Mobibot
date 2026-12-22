package com.mobibot.android.accessibility

import org.json.JSONArray
import org.json.JSONObject
import java.util.ArrayDeque

data class AccessibilitySemanticRecordingSnapshot(
    val events: List<AccessibilitySemanticEvent>,
    val droppedEvents: Int,
)

class AccessibilitySemanticEventBuffer(
    private val maxEvents: Int = 2_000,
) {
    private val events = ArrayDeque<AccessibilitySemanticEvent>()
    private var recording = false
    private var droppedEvents = 0

    init {
        require(maxEvents > 0) { "事件缓冲区容量必须大于零" }
    }

    @Synchronized
    fun start() {
        events.clear()
        droppedEvents = 0
        recording = true
    }

    @Synchronized
    fun append(event: AccessibilitySemanticEvent): Boolean {
        if (!recording) return false
        if (events.size >= maxEvents) {
            events.removeFirst()
            droppedEvents += 1
        }
        events.addLast(event)
        return true
    }

    @Synchronized
    fun stop(): AccessibilitySemanticRecordingSnapshot {
        recording = false
        return AccessibilitySemanticRecordingSnapshot(events.toList(), droppedEvents)
    }

    @Synchronized
    fun clear() {
        recording = false
        events.clear()
        droppedEvents = 0
    }

    @Synchronized
    fun isRecording(): Boolean = recording

    companion object {
        fun toJson(snapshot: AccessibilitySemanticRecordingSnapshot): String {
            val rows = JSONArray()
            snapshot.events.forEach { event ->
                val row = JSONObject()
                    .put("source", "accessibility_semantic")
                    .put("action", event.action)
                    .put("package_name", event.packageName)
                    .put("elapsed_realtime_ns", event.elapsedRealtimeNanos)
                event.deviceSerial?.let { row.put("device_serial", it) }
                event.screenWidth?.let { row.put("screen_width", it) }
                event.screenHeight?.let { row.put("screen_height", it) }
                event.orientation?.let { row.put("orientation", it) }
                event.viewBounds?.let { bounds ->
                    row.put(
                        "view_bounds",
                        JSONObject()
                            .put("left", bounds.left)
                            .put("top", bounds.top)
                            .put("right", bounds.right)
                            .put("bottom", bounds.bottom),
                    )
                    row.put("coordinate_kind", "view_bounds")
                    row.put("confidence", "estimated")
                } ?: run {
                    row.put("coordinate_kind", "none")
                    row.put("confidence", "semantic_only")
                }
                event.scrollX?.let { row.put("scroll_x", it) }
                event.scrollY?.let { row.put("scroll_y", it) }
                event.maxScrollX?.let { row.put("max_scroll_x", it) }
                event.maxScrollY?.let { row.put("max_scroll_y", it) }
                rows.put(row)
            }
            return JSONObject()
                .put("source", "accessibility_semantic")
                .put("coordinate_precision", "estimated_view_bounds_or_semantic_only")
                .put("replayable", false)
                .put("events", rows)
                .put("dropped_events", snapshot.droppedEvents)
                .toString()
        }
    }
}
