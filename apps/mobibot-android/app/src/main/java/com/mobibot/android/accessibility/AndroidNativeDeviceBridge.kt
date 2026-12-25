package com.mobibot.android.accessibility

import com.mobibot.android.capture.MediaProjectionCaptureService
import com.mobibot.android.vision.AndroidTextRecognition
import com.mobibot.android.vision.AndroidScreenVision

/**
 * 提供给 Chaquopy/Python 的窄桥接接口。
 *
 * 方法名使用 snake_case，与 mobibot.AndroidDeviceBridge 协议一致。
 * 未实现的能力明确抛出异常，避免向 Python 端伪报成功。
 */
class AndroidNativeDeviceBridge {
    private var ownedSemanticSession: String? = null

    @Synchronized
    fun start_semantic_event_recording(serial: String) {
        ensure_ready(serial)
        ownedSemanticSession = semanticEventSource.startOwned(serial)
    }

    @Synchronized
    fun stop_semantic_event_recording(serial: String): String {
        require(serial.isNotBlank()) { "设备标识不能为空" }
        val id = ownedSemanticSession ?: throw IllegalStateException("当前没有本机拥有的语义录制会话")
        return semanticEventSource.stopOwned(id).also { ownedSemanticSession = null }
    }

    @Synchronized
    internal fun closeOwnedSemanticRecording() {
        val id = ownedSemanticSession ?: return
        ownedSemanticSession = null
        semanticEventSource.stopIfOwned(id, "activity_destroyed")
    }

    fun ensure_ready(serial: String) {
        require(serial.isNotBlank()) { "设备标识不能为空" }
        MobibotAccessibilityService.current()
    }

    fun tap(serial: String, x: Int, y: Int) {
        ensure_ready(serial)
        MobibotAccessibilityService.current().tap(x, y)
    }

    fun swipe(
        serial: String,
        x1: Int,
        y1: Int,
        x2: Int,
        y2: Int,
        duration_ms: Int,
    ) {
        ensure_ready(serial)
        MobibotAccessibilityService.current().swipe(x1, y1, x2, y2, duration_ms)
    }

    fun supported_keycodes(serial: String): List<String> = listOf(
        "KEYCODE_HOME", "KEYCODE_BACK", "KEYCODE_RECENTS",
        "KEYCODE_NOTIFICATIONS", "KEYCODE_QUICK_SETTINGS",
    )

    fun press(serial: String, keycode: String) {
        ensure_ready(serial)
        MobibotAccessibilityService.current().press(keycode)
    }

    fun text(serial: String, value: String) {
        ensure_ready(serial)
        MobibotAccessibilityService.current().inputText(value)
    }

    fun screen_size(serial: String): IntArray {
        ensure_ready(serial)
        return MobibotAccessibilityService.current().screenSize()
    }

    fun is_app_installed(serial: String, package_name: String): Boolean {
        ensure_ready(serial)
        return MobibotAccessibilityService.current().isAppInstalled(package_name)
    }

    fun launch_app(serial: String, package_name: String): String {
        ensure_ready(serial)
        return MobibotAccessibilityService.current().launchApp(package_name)
    }

    fun screenshot(serial: String): ByteArray {
        require(serial.isNotBlank()) { "设备标识不能为空" }
        return MediaProjectionCaptureService.current().capturePng()
    }

    fun screenshot_jpeg(serial: String, quality: Int): ByteArray {
        require(serial.isNotBlank()) { "设备标识不能为空" }
        // Keep cancellation responsive even when the display stops producing frames.
        return MediaProjectionCaptureService.current().captureJpeg(
            timeoutMs = PREVIEW_FRAME_TIMEOUT_MS,
            quality = quality,
        )
    }

    fun recognize_text(
        serial: String,
        language: String,
        max_results: Int,
        region_x: Int,
        region_y: Int,
        region_width: Int,
        region_height: Int,
    ): String {
        require(serial.isNotBlank()) { "设备标识不能为空" }
        val png = MediaProjectionCaptureService.current().capturePng()
        return AndroidTextRecognition.recognize(
            png, language, max_results,
            region_x, region_y, region_width, region_height
        )
    }

    fun find_color(
        serial: String,
        red: Int,
        green: Int,
        blue: Int,
        tolerance: Int,
        max_results: Int,
        region_x: Int,
        region_y: Int,
        region_width: Int,
        region_height: Int,
        mode: String,
    ): String {
        require(serial.isNotBlank()) { "设备标识不能为空" }
        val png = MediaProjectionCaptureService.current().capturePng()
        return AndroidScreenVision.findColor(
            png, red, green, blue, tolerance, max_results,
            region_x, region_y, region_width, region_height, mode
        )
    }

    fun find_image(
        serial: String,
        template_png: ByteArray,
        threshold: Double,
        max_results: Int,
        region_x: Int,
        region_y: Int,
        region_width: Int,
        region_height: Int,
        scales: List<Double>,
    ): String {
        require(serial.isNotBlank()) { "设备标识不能为空" }
        val screenshot = MediaProjectionCaptureService.current().capturePng()
        return AndroidScreenVision.findImage(
            screenshot, template_png, threshold, max_results,
            region_x, region_y, region_width, region_height, scales
        )
    }

    companion object {
        private const val PREVIEW_FRAME_TIMEOUT_MS = 150L
        internal val semanticEventSource =
            AccessibilitySemanticEventSource()
    }

    fun stop_app(serial: String, package_name: String) {
        ensure_ready(serial)
        throw UnsupportedOperationException("Android 普通应用不能通过无障碍服务强制停止其他应用")
    }
}
