package com.mobibot.android.accessibility

import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidNativeDeviceBridgeTest {
    @Test
    fun exposesCanonicalSupportedSystemKeycodesWithoutAuthorization() {
        val bridge = AndroidNativeDeviceBridge()
        assertTrue(bridge.supported_keycodes("android-local") == listOf(
            "KEYCODE_HOME", "KEYCODE_BACK", "KEYCODE_RECENTS",
            "KEYCODE_NOTIFICATIONS", "KEYCODE_QUICK_SETTINGS",
        ))
    }

    @Test
    fun rejectsBlankSerialBeforeCheckingService() {
        val bridge = AndroidNativeDeviceBridge()
        try {
            bridge.ensure_ready(" ")
            throw AssertionError("空设备标识必须被拒绝")
        } catch (error: IllegalArgumentException) {
            assertTrue(error.message.orEmpty().contains("设备标识"))
        }
    }

    @Test
    fun reportsMissingAccessibilityAuthorization() {
        val bridge = AndroidNativeDeviceBridge()
        try {
            bridge.ensure_ready("android-local")
            throw AssertionError("未授权服务必须拒绝设备操作")
        } catch (error: IllegalStateException) {
            assertTrue(error.message.orEmpty().contains("启用 Mobibot 无障碍服务"))
        }
    }
}
