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
 * this source is deliberately non-replayable. The session stops on service revocation.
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
    private val buffer: AccessibilitySemanticEventBuffer = AccessibilitySemanticEventBuffer(),
) : RecordingEventSource {
    override val descriptor = RecordingEventSourceDescriptor(
        id = "accessibility_semantic",
        coordinatePrecision = "estimated_view_bounds_or_semantic_only",
        replayable = false,
    )

    @Synchronized
    override fun start(deviceSerial: String) {
        ensureReady(deviceSerial)
        require(deviceSerial.isNotBlank()) { "设备标识不能为空" }
        buffer.start()
        setListener { event ->
            val size = screenSize()
            val orientation = if (size[0] >= size[1]) "landscape" else "portrait"
            buffer.append(
                event.copy(
                    deviceSerial = deviceSerial,
                    screenWidth = size[0],
                    screenHeight = size[1],
                    orientation = orientation,
                ),
            )
        }
        setServiceLifecycleListener { connected ->
            if (!connected) {
                // Authorization revocation/disconnect is terminal for this session.
                setListener(null)
                buffer.stop()
            }
        }
    }

    @Synchronized
    override fun stop(): String {
        setServiceLifecycleListener(null)
        setListener(null)
        return AccessibilitySemanticEventBuffer.toJson(buffer.stop())
    }

    @Synchronized
    override fun clear() {
        setServiceLifecycleListener(null)
        setListener(null)
        buffer.clear()
    }

    override fun isRecording(): Boolean = buffer.isRecording()
}
