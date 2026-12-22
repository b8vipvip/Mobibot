package com.mobibot.android.accessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Intent
import android.graphics.Path
import android.os.Build
import android.os.Bundle
import android.view.Display
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityEvent
import android.content.pm.PackageManager
import android.util.DisplayMetrics

/**
 * 用户主动启用的 Android 无障碍服务。
 *
 * 仅执行用户明确触发的本地自动化操作，不读取或上传屏幕内容。
 * 服务关闭或系统撤销授权后，所有控制入口立即不可用。
 */
class MobibotAccessibilityService : AccessibilityService() {
    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit

    override fun onInterrupt() = Unit

    override fun onDestroy() {
        if (instance === this) {
            instance = null
        }
        super.onDestroy()
    }

    fun tap(x: Int, y: Int) {
        requireWithinScreen(x, y)
        val path = Path().apply { moveTo(x.toFloat(), y.toFloat()) }
        dispatch(path, 60L)
    }

    fun swipe(x1: Int, y1: Int, x2: Int, y2: Int, durationMs: Int) {
        requireWithinScreen(x1, y1)
        requireWithinScreen(x2, y2)
        require(durationMs in 1..10_000) { "手势时长必须在 1～10000 毫秒之间" }
        val path = Path().apply {
            moveTo(x1.toFloat(), y1.toFloat())
            lineTo(x2.toFloat(), y2.toFloat())
        }
        dispatch(path, durationMs.toLong())
    }

    fun press(keycode: String) {
        val action = when (keycode.uppercase()) {
            "KEYCODE_HOME", "HOME" -> GLOBAL_ACTION_HOME
            "KEYCODE_BACK", "BACK" -> GLOBAL_ACTION_BACK
            "KEYCODE_RECENTS", "RECENTS" -> GLOBAL_ACTION_RECENTS
            "KEYCODE_NOTIFICATIONS", "NOTIFICATIONS" -> GLOBAL_ACTION_NOTIFICATIONS
            "KEYCODE_QUICK_SETTINGS", "QUICK_SETTINGS" -> GLOBAL_ACTION_QUICK_SETTINGS
            else -> throw IllegalArgumentException("暂不支持的系统按键：$keycode")
        }
        check(performGlobalAction(action)) { "Android 系统拒绝执行按键：$keycode" }
    }

    fun inputText(value: String) {
        val node = rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: throw IllegalStateException("当前没有可输入文本的焦点控件")
        try {
            val arguments = Bundle().apply {
                putCharSequence(
                    AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,
                    value,
                )
            }
            check(node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, arguments)) {
                "当前输入控件不允许设置文本"
            }
        } finally {
            node.recycle()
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

    fun launchApp(packageName: String): String {
        val intent = packageManager.getLaunchIntentForPackage(packageName)
            ?: throw IllegalArgumentException("找不到可启动的应用：$packageName")
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        startActivity(intent)
        return "launched"
    }

    private fun dispatch(path: Path, durationMs: Long) {
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, durationMs))
            .build()
        check(dispatchGesture(gesture, null, null)) {
            "Android 无障碍服务未能提交手势，请检查授权状态"
        }
    }

    private fun requireWithinScreen(x: Int, y: Int) {
        val size = screenSize()
        require(x in 0 until size[0] && y in 0 until size[1]) {
            "屏幕坐标超出当前屏幕范围：(${x}, ${y})，屏幕尺寸：${size[0]}x${size[1]}"
        }
    }

    companion object {
        @Volatile
        private var instance: MobibotAccessibilityService? = null

        fun current(): MobibotAccessibilityService =
            instance ?: throw IllegalStateException("请先在系统设置中启用 Mobibot 无障碍服务")

        fun isConnected(): Boolean = instance != null
    }
}
