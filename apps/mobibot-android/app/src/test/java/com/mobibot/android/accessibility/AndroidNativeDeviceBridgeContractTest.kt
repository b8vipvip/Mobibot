package com.mobibot.android.accessibility

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.lang.reflect.Modifier

class AndroidNativeDeviceBridgeContractTest {
    @Test
    fun pythonBridgePublicJvmSignaturesMatchSdkContract() {
        val bridge = AndroidNativeDeviceBridge::class.java
        val string = String::class.java
        val int = Int::class.javaPrimitiveType!!
        val boolean = Boolean::class.javaPrimitiveType!!
        val double = Double::class.javaPrimitiveType!!
        val void = Void.TYPE
        val bytes = ByteArray::class.java
        val list = List::class.java

        fun verify(name: String, result: Class<*>, vararg parameters: Class<*>) {
            val method = bridge.getDeclaredMethod(name, *parameters)
            assertTrue("Expected public instance bridge: $name", Modifier.isPublic(method.modifiers))
            assertTrue("Unexpected static bridge: $name", !Modifier.isStatic(method.modifiers))
            assertEquals("Return contract: $name", result, method.returnType)
        }

        verify("ensure_ready", void, string)
        verify("tap", void, string, int, int)
        verify("swipe", void, string, int, int, int, int, int)
        verify("press", void, string, string)
        verify("text", void, string, string)
        verify("screen_size", IntArray::class.java, string)
        verify("is_app_installed", boolean, string, string)
        verify("launch_app", string, string, string)
        verify("stop_app", void, string, string)
        verify("screenshot", bytes, string)
        verify("recognize_text", string, string, string, int, int, int, int, int)
        verify("recognize_text", string, string, string, int)
        verify("find_color", string, string, int, int, int, int, int, int, int, int, int, string)
        verify("find_image", string, string, bytes, double, int, int, int, int, int, list)

        verify("supported_keycodes", list, string)
        verify("supports_screen_bound_gestures", boolean, string)
        verify("tap_at_screen_size", boolean, string, int, int, int, int)
        verify("swipe_at_screen_size", boolean, string, int, int, int, int, int, int, int)

        // Host-only extensions are separate from the portable DeviceBackend contract.
        verify("screenshot_jpeg", bytes, string, int)
        verify("start_semantic_event_recording", void, string)
        verify("stop_semantic_event_recording", string, string)
    }
}
