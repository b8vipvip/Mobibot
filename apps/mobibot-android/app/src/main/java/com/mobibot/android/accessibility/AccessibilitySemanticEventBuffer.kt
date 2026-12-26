package com.mobibot.android.accessibility

import org.json.JSONArray
import org.json.JSONObject
import java.util.ArrayDeque
import java.util.UUID

data class AccessibilitySemanticRecordingSnapshot(
    val sessionId: String,
    val events: List<AccessibilitySemanticEvent>,
    val droppedEvents: Long,
    val stopReason: String?,
)

class AccessibilitySemanticEventBuffer(
    private val maxEvents: Int = 2_000,
) {
    private val events = ArrayDeque<AccessibilitySemanticEvent>()
    private var recording = false
    private var droppedEvents = 0L
    private var sessionId: String? = null
    private var stopReason: String? = null
    private var lastEventTimestampNs: Long? = null

    init {
        require(maxEvents > 0) { "事件缓冲区容量必须大于零" }
    }

    @Synchronized
    fun start(): String {
        check(!recording) { "当前语义录制会话尚未结束" }
        events.clear()
        droppedEvents = 0
        stopReason = null
        lastEventTimestampNs = null
        sessionId = UUID.randomUUID().toString()
        recording = true
        return sessionId!!
    }

    @Synchronized
    fun append(event: AccessibilitySemanticEvent): Boolean {
        if (!recording) return false
        val timestamp = event.elapsedRealtimeNanos
        val previousTimestamp = lastEventTimestampNs
        if (timestamp < 0L || (previousTimestamp != null && timestamp < previousTimestamp)) {
            recording = false
            stopReason = "source_timestamp_regressed"
            return false
        }
        if (events.size >= maxEvents) {
            events.removeFirst()
            droppedEvents += 1L
        }
        events.addLast(event)
        lastEventTimestampNs = timestamp
        return true
    }

    @Synchronized
    internal fun readBatch(session: String, after: Long, limit: Int): String {
        check(recording && sessionId == session) { "语义录制会话无效或已经停止" }
        val dropped = droppedEvents
        val latest = dropped + events.size
        require(after in 0L..latest && limit in 1..128) { "无效的语义事件游标或批量大小" }
        val base = maxOf(after, dropped)
        val page = events.asSequence().drop((base - dropped).toInt()).take(limit).toList()
        val snapshot = AccessibilitySemanticRecordingSnapshot(session, page, droppedEvents, null)
        val serialized = JSONObject(toJson(snapshot))
        val rows = serialized.getJSONArray("events")
        page.indices.forEach { index ->
            rows.getJSONObject(index).put("sequence", base + index + 1)
        }
        // Build the incremental envelope from an explicit allowlist rather than
        // reusing the terminal snapshot object. This keeps stop diagnostics out
        // of active pages regardless of JSONObject's null-value behavior.
        return JSONObject()
            .put("version", 1)
            .put("source", serialized.getString("source"))
            .put("session_id", serialized.getString("session_id"))
            .put("coordinate_precision", serialized.getString("coordinate_precision"))
            .put("replayable", serialized.getBoolean("replayable"))
            .put("events", rows)
            .put("dropped_events", dropped)
            .put("lost_since_cursor", base - after)
            .put("next_cursor", base + page.size)
            .put("has_more", base + page.size < latest)
            .toString()
    }

    @Synchronized
    fun stop(reason: String? = "user_stopped"): AccessibilitySemanticRecordingSnapshot {
        recording = false
        if (stopReason == null) stopReason = reason
        return snapshot()
    }

    @Synchronized
    fun clear() {
        recording = false
        events.clear()
        droppedEvents = 0
        sessionId = null
        stopReason = null
        lastEventTimestampNs = null
    }

    @Synchronized
    fun isRecording(): Boolean = recording

    @Synchronized
    private fun snapshot(): AccessibilitySemanticRecordingSnapshot =
        AccessibilitySemanticRecordingSnapshot(
            sessionId = sessionId ?: throw IllegalStateException("当前没有语义录制会话"),
            events = events.toList(),
            droppedEvents = droppedEvents,
            stopReason = stopReason,
        )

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
                .put("session_id", snapshot.sessionId)
                .put("coordinate_precision", "estimated_view_bounds_or_semantic_only")
                .put("replayable", false)
                .put("events", rows)
                .put("dropped_events", snapshot.droppedEvents)
                .put("stop_reason", snapshot.stopReason)
                .toString()
        }
    }
}
