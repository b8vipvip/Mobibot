package com.mobibot.android.accessibility

import org.junit.Assert.assertThrows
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
    @Test
    fun everyNativePathRejectsNonLocalIdentityBeforeAccessingService() {
        val bridge = AndroidNativeDeviceBridge()
        for (serial in listOf("", " ", "other-device", "android-local ", "ANDROID-LOCAL")) {
            val calls = listOf<() -> Any?>(
                { bridge.ensure_ready(serial) },
                { bridge.tap(serial, 1, 2) },
                { bridge.swipe(serial, 1, 2, 3, 4, 100) },
                { bridge.supported_keycodes(serial) },
                { bridge.press(serial, "KEYCODE_HOME") },
                { bridge.text(serial, "fixture") },
                { bridge.screen_size(serial) },
                { bridge.is_app_installed(serial, "com.example.fixture") },
                { bridge.launch_app(serial, "com.example.fixture") },
                { bridge.stop_app(serial, "com.example.fixture") },
                { bridge.screenshot(serial) },
                { bridge.screenshot_jpeg(serial, 72) },
                { bridge.recognize_text(serial, "zh", 1, -1, -1, -1, -1) },
                { bridge.recognize_text(serial, "zh", 1) },
                { bridge.find_color(serial, 0, 0, 0, 0, 1, -1, -1, -1, -1, "rgb") },
                { bridge.find_image(serial, byteArrayOf(1), 0.9, 1, -1, -1, -1, -1, listOf(1.0)) },
                { bridge.start_semantic_event_recording(serial) },
                { bridge.stop_semantic_event_recording(serial) },
            )
            calls.forEach { call ->
                val error = assertThrows(IllegalArgumentException::class.java) { call() }
                assertTrue(error.message.orEmpty().contains("设备标识"))
            }
        }
    }
}
