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
        require(isSupportedSemanticDeviceSerial(serial)) { "设备标识格式无效" }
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
    private val setServiceInterruptionListener: ((() -> Unit)?) -> Unit = { listener ->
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
    private var lastSession: String? = null
    private var activeDeviceSerial: String? = null
    private var initialScreenSize: Pair<Int, Int>? = null
    private val terminationObservers = linkedMapOf<Any, () -> Unit>()

    override fun start(deviceSerial: String) {
        startOwned(deviceSerial)
    }

    @Synchronized
    internal fun startOwned(deviceSerial: String): String {
        require(isSupportedSemanticDeviceSerial(deviceSerial)) { "设备标识格式无效" }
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
        lastSession = id
        try {
            setListener { event -> appendForActiveSession(id, event) }
            setServiceInterruptionListener { interrupt(id) }
            setServiceLifecycleListener { connected ->
                if (!connected) revoke(id)
            }
            check(session == id && buffer.isRecording()) { "语义录制授权已失效" }
        } catch (error: Throwable) {
            try {
                stopForReason("listener_setup_failed")
            } catch (cleanup: Throwable) {
                error.addSuppressed(cleanup)
            }
            throw error
        }
        return id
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

    /**
     * Register shutdown for the exact explicitly authorized recording session.
     * Registration fails if it is already stopped; unsubscribe does not stop recording.
     */
    @Synchronized
    internal fun observeTermination(id: String, onTerminate: () -> Unit): AutoCloseable? {
        if (session != id || !buffer.isRecording()) return null
        val token = Any()
        terminationObservers[token] = onTerminate
        return AutoCloseable {
            synchronized(this) { terminationObservers.remove(token) }
        }
    }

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
        val normalized = AndroidSemanticEventNormalizer.normalize(
            event = event,
            deviceSerial = serial,
            screenWidth = size[0],
            screenHeight = size[1],
            orientation = orientation,
        ) ?: return
        val accepted = buffer.append(normalized)
        if (!accepted && !buffer.isRecording()) {
            // The buffer can stop itself when its source clock regresses.
            // Mirror that terminal state at the owner boundary immediately:
            // invalidate the session, notify ADB readers, and detach callbacks.
            invalidateSession()
            detachListeners()
        }
    }

    @Synchronized
    private fun stopForReason(reason: String) {
        if (!buffer.isRecording()) return
        // Invalidate the owner before detaching listeners. Even a failed detach
        // or late callback cannot append additional events after a stop.
        buffer.stop(reason)
        invalidateSession()
        detachListeners()
    }

    private fun invalidateSession() {
        session = null
        activeDeviceSerial = null
        initialScreenSize = null
        // Close read channels immediately on stop/revocation, before listener
        // detach. Removing the set first prevents observer reentrancy or a late
        // close from touching a newly authorized session.
        val observers = terminationObservers.values.toList()
        terminationObservers.clear()
        observers.forEach { observer -> runCatching { observer() } }
    }

    @Synchronized
    internal fun stopIfOwned(id: String, reason: String): Boolean {
        if (session != id || !buffer.isRecording()) return false
        stopForReason(reason)
        return true
    }

    @Synchronized
    internal fun stopOwned(id: String): String {
        check(lastSession == id) { "语义录制会话已变化，拒绝停止其他会话" }
        return stop()
    }

    private fun detachListeners() {
        try {
            setListener(null)
        } finally {
            try {
                setServiceLifecycleListener(null)
            } finally {
                setServiceInterruptionListener(null)
            }
        }
    }

    @Synchronized
    override fun stop(): String {
        val snapshot = buffer.stop()
        invalidateSession()
        detachListeners()
        return AccessibilitySemanticEventBuffer.toJson(snapshot)
    }

    @Synchronized
    override fun clear() {
        buffer.clear()
        lastSession = null
        invalidateSession()
        detachListeners()
    }

    override fun isRecording(): Boolean = buffer.isRecording()
}
