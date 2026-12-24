package com.mobibot.android.accessibility

data class RecordingEventSourceDescriptor(
    val id: String,
    val coordinatePrecision: String,
    val replayable: Boolean,
)

interface RecordingEventSource {
    val descriptor: RecordingEventSourceDescriptor

    fun start(deviceSerial: String)

    fun stop(): String

    fun clear()

    fun isRecording(): Boolean
}

/**
 * Accessibility semantic source.
 *
 * It emits click/scroll semantics and touch-interaction lifecycle markers only.
 * View bounds are estimates, touch lifecycle events have no coordinates, and
 * this source is deliberately non-replayable. Screen rotation and service
 * revocation terminate the session rather than mixing coordinate spaces.
 */
class AccessibilitySemanticEventSource(
    private val ensureReady: (String) -> Unit = { serial ->
        require(serial.isNotBlank()) { "设备标识不能为空" }
        MobibotAccessibilityService.current()
    },
    private val screenSize: () -> IntArray = {
        MobibotAccessibilityService.current().screenSize()
    },
    private val setListener: (((AccessibilitySemanticEvent) -> Unit)?) -> Unit = { listener ->
        MobibotAccessibilityService.setSemanticEventListener(listener)
    },
    private val setServiceLifecycleListener: (((Boolean) -> Unit)?) -> Unit = { listener ->
        MobibotAccessibilityService.setServiceLifecycleListener(listener)
    },
    private val setServiceInterruptionListener: (((() -> Unit)?) -> Unit = { listener ->
        MobibotAccessibilityService.setServiceInterruptionListener(listener)
    },
    private val buffer: AccessibilitySemanticEventBuffer = AccessibilitySemanticEventBuffer(),
) : RecordingEventSource {
    override val descriptor = RecordingEventSourceDescriptor(
        id = "accessibility_semantic",
        coordinatePrecision = "estimated_view_bounds_or_semantic_only",
        replayable = false,
    )

    private var session: String? = null
    private var activeDeviceSerial: String? = null
    private var initialScreenSize: Pair<Int, Int>? = null

    @Synchronized
    override fun start(deviceSerial: String) {
        require(deviceSerial.isNotBlank()) { "设备标识不能为空" }
        check(!buffer.isRecording()) { "当前语义录制会话尚未结束" }
        ensureReady(deviceSerial)
        val size = screenSize()
        require(size.size >= 2 && size[0] > 0 && size[1] > 0) {
            "无法获取有效的手机屏幕尺寸"
        }
        activeDeviceSerial = deviceSerial
        initialScreenSize = size[0] to size[1]
        val id = buffer.start()
        session = id
        setListener { event -> appendForActiveSession(id, event) }
        setServiceInterruptionListener { interrupt(id) }
        setServiceLifecycleListener { connected ->
            if (!connected) revoke(id)
        }
    }

    @Synchronized
    private fun revoke(id: String) {
        if (session == id) stopForReason("accessibility_service_revoked")
    }

    @Synchronized
    private fun interrupt(id: String) {
        if (session == id) stopForReason("accessibility_service_interrupted")
    }

    @Synchronized
    internal fun activeSessionId(): String? = session

    @Synchronized
    internal fun readBatch(serial: String, id: String, after: Long, limit: Int): String {
        check(serial == activeDeviceSerial && id == session) { "设备或录制会话不匹配" }
        check(currentSize() != null) { "屏幕配置已失效" }
        return buffer.readBatch(id, after, limit)
    }

    private fun currentSize(): IntArray? {
        val expected = initialScreenSize ?: return null
        val size = try {
            screenSize()
        } catch (_: RuntimeException) {
            stopForReason("screen_size_unavailable")
            return null
        }
        if (size.size < 2 || size[0] <= 0 || size[1] <= 0) {
            stopForReason("screen_size_unavailable")
            return null
        }
        if ((size[0] to size[1]) != expected) {
            stopForReason("screen_configuration_changed")
            return null
        }
        return size
    }

    @Synchronized
    private fun appendForActiveSession(id: String, event: AccessibilitySemanticEvent) {
        if (session != id || !buffer.isRecording()) return
        val serial = activeDeviceSerial ?: return
        val size = currentSize() ?: return
        val orientation = if (size[0] >= size[1]) "landscape" else "portrait"
        buffer.append(
            event.copy(
                deviceSerial = serial,
                screenWidth = size[0],
                screenHeight = size[1],
                orientation = orientation,
            ),
        )
    }

    @Synchronized
    private fun stopForReason(reason: String) {
        if (!buffer.isRecording()) return
        setListener(null)
        setServiceLifecycleListener(null)
        setServiceInterruptionListener(null)
        buffer.stop(reason)
        session = null
        activeDeviceSerial = null
        initialScreenSize = null
    }

    @Synchronized
    override fun stop(): String {
        setServiceLifecycleListener(null)
        setServiceInterruptionListener(null)
        setListener(null)
        val result = AccessibilitySemanticEventBuffer.toJson(buffer.stop())
        session = null
        activeDeviceSerial = null
        initialScreenSize = null
        return result
    }

    @Synchronized
    override fun clear() {
        setServiceLifecycleListener(null)
        setServiceInterruptionListener(null)
        setListener(null)
        buffer.clear()
        session = null
        activeDeviceSerial = null
        initialScreenSize = null
    }

    override fun isRecording(): Boolean = buffer.isRecording()
}
