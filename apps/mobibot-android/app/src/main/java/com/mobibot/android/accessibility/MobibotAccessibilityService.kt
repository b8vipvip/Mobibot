package com.mobibot.android.accessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Intent
import android.graphics.Path
import android.graphics.Rect
import android.os.SystemClock
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Display
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityEvent
import android.content.pm.PackageManager
import android.util.DisplayMetrics

data class AccessibilityViewBounds(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
)

data class AccessibilitySemanticEvent(
    val action: String,
    val packageName: String?,
    val viewBounds: AccessibilityViewBounds?,
    val scrollX: Int?,
    val scrollY: Int?,
    val maxScrollX: Int?,
    val maxScrollY: Int?,
    val elapsedRealtimeNanos: Long,
    val deviceSerial: String? = null,
    val screenWidth: Int? = null,
    val screenHeight: Int? = null,
    val orientation: String? = null,
)

/**
 * 用户主动启用的 Android 无障碍服务。
 *
 * 仅执行用户明确触发的本地自动化操作，不读取或上传屏幕内容。
 * 服务关闭或系统撤销授权后，所有控制入口立即不可用。
 */
class MobibotAccessibilityService : AccessibilityService() {
    private val gestureFence = GestureDispatchFence()

    override fun onServiceConnected() {
        super.onServiceConnected()
        gestureFence.invalidate()
        instance = this
        try {
            serviceLifecycleListener?.invoke(true)
        } catch (_: RuntimeException) {
            // 生命周期回调异常不能影响无障碍服务连接。
        }
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event == null || semanticEventListener == null) return
        val action = semanticActionFor(event.eventType) ?: return
        val bounds = if (action == "view_clicked" || action == "view_scrolled") {
            readSourceBounds(event)
        } else {
            null
        }
        val semanticEvent = AccessibilitySemanticEvent(
            action = action,
            packageName = event.packageName?.toString(),
            viewBounds = bounds,
            scrollX = if (action == "view_scrolled") event.scrollX else null,
            scrollY = if (action == "view_scrolled") event.scrollY else null,
            maxScrollX = if (action == "view_scrolled") event.maxScrollX else null,
            maxScrollY = if (action == "view_scrolled") event.maxScrollY else null,
            elapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos(),
        )
        try {
            semanticEventListener?.invoke(semanticEvent)
        } catch (_: RuntimeException) {
            // 录制回调异常不能中断 Android 无障碍事件分发。
        }
    }

    private fun readSourceBounds(event: AccessibilityEvent): AccessibilityViewBounds? {
        val node = try {
            event.source
        } catch (_: RuntimeException) {
            null
        } ?: return null
        return try {
            val rect = Rect()
            node.getBoundsInScreen(rect)
            AccessibilityViewBounds(rect.left, rect.top, rect.right, rect.bottom)
        } finally {
            node.recycle()
        }
    }

    override fun onInterrupt() {
        gestureFence.interruptWaiter()
        semanticEventListener = null
        val interruptionListener = serviceInterruptionListener
        serviceInterruptionListener = null
        try {
            interruptionListener?.invoke()
        } catch (_: RuntimeException) {
            // A recording callback must not escape into Android's service lifecycle.
        }
    }

    override fun onUnbind(intent: Intent): Boolean {
        deactivate()
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        deactivate()
        super.onDestroy()
    }

    private fun deactivate() {
        gestureFence.invalidate()
        if (instance === this) {
            instance = null
            semanticEventListener = null
            val lifecycleListener = serviceLifecycleListener
            serviceLifecycleListener = null
            serviceInterruptionListener = null
            try {
                lifecycleListener?.invoke(false)
            } catch (_: RuntimeException) {
                // 生命周期回调异常不能阻止系统撤销服务。
            }
        }
    }

    fun tap(x: Int, y: Int) = tapWithinSize(x, y, screenSize())

    internal fun tapAtScreenSize(x: Int, y: Int, expectedSize: IntArray) {
        requireExpectedScreenSize(expectedSize)
        tapWithinSize(x, y, expectedSize)
    }

    private fun tapWithinSize(x: Int, y: Int, size: IntArray) {
        requireWithinScreen(x, y, size)
        val path = Path().apply { moveTo(x.toFloat(), y.toFloat()) }
        dispatch(path, 60L, size)
    }

    fun swipe(x1: Int, y1: Int, x2: Int, y2: Int, durationMs: Int) =
        swipeWithinSize(x1, y1, x2, y2, durationMs, screenSize())

    internal fun swipeAtScreenSize(
        x1: Int, y1: Int, x2: Int, y2: Int, durationMs: Int, expectedSize: IntArray,
    ) {
        requireExpectedScreenSize(expectedSize)
        swipeWithinSize(x1, y1, x2, y2, durationMs, expectedSize)
    }

    private fun requireExpectedScreenSize(expectedSize: IntArray) {
        require(expectedSize.size == 2 && expectedSize.all { it > 0 }) { "预期屏幕尺寸无效" }
        if (!screenSize().contentEquals(expectedSize)) throw AndroidDisplayChangedException()
    }

    private fun swipeWithinSize(
        x1: Int, y1: Int, x2: Int, y2: Int, durationMs: Int, size: IntArray,
    ) {
        requireWithinScreen(x1, y1, size)
        requireWithinScreen(x2, y2, size)
        require(durationMs in 1..10_000) { "手势时长必须在 1～10000 毫秒之间" }
        val path = Path().apply {
            moveTo(x1.toFloat(), y1.toFloat())
            lineTo(x2.toFloat(), y2.toFloat())
        }
        dispatch(path, durationMs.toLong(), size)
    }

    fun press(keycode: String) {
        gestureFence.withSynchronousInput({ instance === this }) { recheck ->
            val action = when (keycode.uppercase()) {
                "KEYCODE_HOME", "HOME" -> GLOBAL_ACTION_HOME
                "KEYCODE_BACK", "BACK" -> GLOBAL_ACTION_BACK
                "KEYCODE_RECENTS", "RECENTS" -> GLOBAL_ACTION_RECENTS
                "KEYCODE_NOTIFICATIONS", "NOTIFICATIONS" -> GLOBAL_ACTION_NOTIFICATIONS
                "KEYCODE_QUICK_SETTINGS", "QUICK_SETTINGS" -> GLOBAL_ACTION_QUICK_SETTINGS
                else -> throw IllegalArgumentException("暂不支持的系统按键：$keycode")
            }
            recheck()
            check(performGlobalAction(action)) { "Android 系统拒绝执行按键：$keycode" }
        }
    }

    fun inputText(value: String) {
        gestureFence.withSynchronousInput({ instance === this }) { recheck ->
            withFocusedInputNode(
                root = rootInActiveWindow,
                findFocus = { it.findFocus(AccessibilityNodeInfo.FOCUS_INPUT) },
                recycle = { it.recycle() },
                refreshAndFocused = { it.refresh() && it.isFocused },
                recheckOwner = recheck,
            ) { node ->
                val arguments = Bundle().apply {
                    putCharSequence(
                        AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,
                        value,
                    )
                }
                check(node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, arguments)) {
                    "当前输入控件不允许设置文本"
                }
            }
        }
    }

    fun screenSize(): IntArray {
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        val displayManager = getSystemService(WINDOW_SERVICE) as android.view.WindowManager
        displayManager.defaultDisplay.getRealMetrics(metrics)
        return intArrayOf(metrics.widthPixels, metrics.heightPixels)
    }

    fun isAppInstalled(packageName: String): Boolean {
        return try {
            if (Build.VERSION.SDK_INT >= 33) {
                packageManager.getPackageInfo(
                    packageName,
                    PackageManager.PackageInfoFlags.of(0),
                )
            } else {
                @Suppress("DEPRECATION")
                packageManager.getPackageInfo(packageName, 0)
            }
            true
        } catch (_: PackageManager.NameNotFoundException) {
            false
        }
    }

    fun launchApp(packageName: String): String =
        gestureFence.withSynchronousInput({ instance === this }) { recheck ->
            val intent = packageManager.getLaunchIntentForPackage(packageName)
                ?: throw IllegalArgumentException("找不到可启动的应用：$packageName")
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            recheck()
            startActivity(intent)
            "launched"
        }

    private fun dispatch(path: Path, durationMs: Long, expectedSize: IntArray) {
        // Delivery of the result callback must remain possible while the
        // worker waits. Never block Android's main event loop.
        check(Looper.myLooper() !== Looper.getMainLooper()) { "手势必须由后台任务提交" }
        check(instance === this) { "无障碍服务已变化，拒绝发送旧请求" }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, durationMs))
            .build()
        val receipt = gestureFence.begin()
        if (instance !== this || !gestureFence.canDispatch(receipt)) {
            gestureFence.finish(receipt, GestureDispatchResult.REJECTED)
            throw IllegalStateException("无障碍服务已变化，未继续发送旧请求")
        }
        val callback = object : AccessibilityService.GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription) {
                gestureFence.finish(receipt, GestureDispatchResult.COMPLETED)
            }

            override fun onCancelled(gestureDescription: GestureDescription) {
                gestureFence.finish(receipt, GestureDispatchResult.CANCELLED)
            }
        }
        // A rotation between coordinate validation and the actual Binder call
        // must not send a still-in-bounds point in the wrong coordinate space.
        gestureFence.requirePreflight(receipt, expectedSize, ::screenSize) { instance === this }
        val accepted = try {
            dispatchGesture(gesture, callback, Handler(Looper.getMainLooper()))
        } catch (error: RuntimeException) {
            // A thrown binder call is not proof that the gesture had no effect.
            // Keep the exact attempt fenced until a callback or service loss.
            receipt.markUnknown()
            throw IllegalStateException("Android 手势提交异常，结果未知；请核对设备，不会自动重放。", error)
        }
        if (!accepted) {
            gestureFence.finish(receipt, GestureDispatchResult.REJECTED)
            throw IllegalStateException("Android 无障碍服务未能提交手势，请检查授权状态")
        }
        val result = try {
            receipt.await(durationMs + 2_000L)
        } catch (error: InterruptedException) {
            receipt.markUnknown()
            Thread.currentThread().interrupt()
            throw IllegalStateException("等待 Android 手势回执被中断，结果未知；不会自动重放。", error)
        }
        when (result) {
            GestureDispatchResult.COMPLETED -> Unit
            GestureDispatchResult.CANCELLED ->
                throw IllegalStateException("Android 系统取消了手势，部分动作可能生效；请核对设备，不会自动重放。")
            GestureDispatchResult.UNKNOWN ->
                throw IllegalStateException("Android 手势完成状态未知；等待回执或重新授权前不会发送新手势。")
            GestureDispatchResult.REJECTED ->
                throw IllegalStateException("Android 拒绝手势")
        }
    }

    private fun requireWithinScreen(x: Int, y: Int, size: IntArray) {
        require(x in 0 until size[0] && y in 0 until size[1]) {
            "屏幕坐标超出当前屏幕范围：(${x}, ${y})，屏幕尺寸：${size[0]}x${size[1]}"
        }
    }

    companion object {
        @Volatile
        private var instance: MobibotAccessibilityService? = null

        @Volatile
        private var semanticEventListener: ((AccessibilitySemanticEvent) -> Unit)? = null

        @Volatile
        private var serviceLifecycleListener: ((Boolean) -> Unit)? = null

        @Volatile
        private var serviceInterruptionListener: (() -> Unit)? = null

        /**
         * 仅在用户明确开始语义事件录制时设置；传 null 立即停止分发。
         * 事件不包含控件文本、contentDescription 或输入框内容。
         */
        fun setSemanticEventListener(listener: ((AccessibilitySemanticEvent) -> Unit)?) {
            semanticEventListener = listener
        }

        /**
         * Registers the active recording source for service disconnect/revocation.
         * The current state is delivered immediately to close the registration race.
         */
        fun setServiceLifecycleListener(listener: ((Boolean) -> Unit)?) {
            serviceLifecycleListener = listener
            try {
                listener?.invoke(instance != null)
            } catch (_: RuntimeException) {
                // A client callback must not break service lifecycle handling.
            }
        }

        /** Stops an active semantic recording when Android interrupts this service. */
        fun setServiceInterruptionListener(listener: (() -> Unit)?) {
            serviceInterruptionListener = listener
        }

        fun current(): MobibotAccessibilityService =
            instance ?: throw IllegalStateException("请先在系统设置中启用 Mobibot 无障碍服务")

        fun isConnected(): Boolean = instance != null

        /**
         * Touch interaction events are lifecycle signals only; Android does not
         * provide raw finger coordinates through these events. We deliberately
         * do not request touch-exploration mode, which could change user input.
         */
        internal fun semanticActionFor(eventType: Int): String? = when (eventType) {
            AccessibilityEvent.TYPE_VIEW_CLICKED -> "view_clicked"
            AccessibilityEvent.TYPE_VIEW_SCROLLED -> "view_scrolled"
            AccessibilityEvent.TYPE_TOUCH_INTERACTION_START -> "touch_interaction_start"
            AccessibilityEvent.TYPE_TOUCH_INTERACTION_END -> "touch_interaction_end"
            else -> null
        }
    }
}
