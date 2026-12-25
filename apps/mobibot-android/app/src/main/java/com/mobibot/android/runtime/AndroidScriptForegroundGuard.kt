package com.mobibot.android.runtime

/** Do not start device work unless preparation and foreground startup both succeed. */
object AndroidScriptForegroundGuard {
    fun prepare(
        hasActiveTask: () -> Boolean,
        readAssets: () -> String,
        startForeground: () -> Unit,
        stopForeground: () -> Unit,
    ): String {
        check(!hasActiveTask()) { "已有设备任务正在运行，请先停止当前任务" }
        val assets = readAssets()
        try {
            startForeground()
        } catch (error: Throwable) {
            // Startup might partially succeed; do not hide its error or start the task.
            try {
                stopForeground()
            } catch (cleanup: Throwable) {
                error.addSuppressed(cleanup)
            }
            throw error
        }
        return assets
    }

    /** A notification cleanup failure must never block terminal UI recovery. */
    fun finish(stopForeground: () -> Unit): String =
        try {
            stopForeground()
            ""
        } catch (error: Throwable) {
            "\n（前台任务通知清理失败：${error.message}）"
        }
}
