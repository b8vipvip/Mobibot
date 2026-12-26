package com.mobibot.android.accessibility

/**
 * Keep native accessibility observations inside the Python SDK's strict
 * semantic-recording contract before they enter the bounded event buffer.
 */
internal fun isSupportedSemanticDeviceSerial(value: String): Boolean =
    value.length in 1..256 && value.all { it.code in 0x21..0x7e }

internal object AndroidSemanticEventNormalizer {
    private val packageNamePattern =
        Regex("^[A-Za-z_][A-Za-z0-9_]*(?:\\.[A-Za-z_][A-Za-z0-9_]*)*$")
    private val allowedActions = setOf(
        "view_clicked",
        "view_scrolled",
        "touch_interaction_start",
        "touch_interaction_end",
    )

    fun normalize(
        event: AccessibilitySemanticEvent,
        deviceSerial: String,
        screenWidth: Int,
        screenHeight: Int,
        orientation: String,
    ): AccessibilitySemanticEvent? {
        if (!isSupportedSemanticDeviceSerial(deviceSerial) || screenWidth <= 0 || screenHeight <= 0) return null
        if (orientation !in setOf("portrait", "landscape")) return null
        if (event.action !in allowedActions || event.elapsedRealtimeNanos < 0L) return null
        val packageName = event.packageName
            ?.takeIf { it.length in 1..255 && packageNamePattern.matches(it) }
            ?: return null
        val bounds = event.viewBounds?.takeIf {
            it.left >= 0 && it.top >= 0 &&
                it.right >= it.left && it.bottom >= it.top &&
                it.right <= screenWidth && it.bottom <= screenHeight
        }
        // Android custom containers can expose negative scroll offsets. The SDK
        // contract intentionally accepts only non-negative 32-bit scroll facts;
        // omit invalid optional facts rather than rejecting the whole observation.
        return event.copy(
            packageName = packageName,
            viewBounds = bounds,
            scrollX = event.scrollX?.takeIf { it >= 0 },
            scrollY = event.scrollY?.takeIf { it >= 0 },
            maxScrollX = event.maxScrollX?.takeIf { it >= 0 },
            maxScrollY = event.maxScrollY?.takeIf { it >= 0 },
            deviceSerial = deviceSerial,
            screenWidth = screenWidth,
            screenHeight = screenHeight,
            orientation = orientation,
        )
    }
}
