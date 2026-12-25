package com.mobibot.android.runtime

/** Reserve the foreground preparation and cleanup for exactly one script attempt. */
object AndroidScriptForegroundGuard {
    class Prepared internal constructor(val assets: String, internal val token: Any)

    private val lock = Any()
    private var owner: Any? = null

    fun prepare(
        hasActiveTask: () -> Boolean,
        readAssets: () -> String,
        startForeground: () -> Unit,
        stopForeground: () -> Unit,
    ): Prepared {
        val token = Any()
        synchronized(lock) {
            check(owner == null) { "另一个脚本仍在准备或清理前台通知" }
            owner = token
        }
        var attempted = false
        try {
            check(!hasActiveTask()) { "已有设备任务正在运行，请先停止当前任务" }
            val assets = readAssets()
            // Asset loading can outlive the initial readiness check.
            check(!hasActiveTask()) { "设备任务状态已变化，请重新启动脚本" }
            attempted = true
            startForeground()
            return Prepared(assets, token)
        } catch (error: Throwable) {
            // Startup might partially succeed. Keep ownership until cleanup,
            // so a newer attempt cannot have its notification stopped here.
            try {
                if (attempted) stopForeground()
            } catch (cleanup: Throwable) {
                error.addSuppressed(cleanup)
            } finally {
                synchronized(lock) { if (owner === token) owner = null }
            }
            throw error
        }
    }

    /** A stale or duplicate terminal callback may not stop a newer notification. */
    fun finish(prepared: Prepared, stopForeground: () -> Unit): String = synchronized(lock) {
        if (owner !== prepared.token) return@synchronized ""
        try {
            stopForeground()
            ""
        } catch (error: Throwable) {
            "\n（前台任务通知清理失败：${error.message}）"
        } finally {
            owner = null
        }
    }

    /** Activity destruction may clean an orphan only when no attempt owns it. */
    fun cleanupUnowned(hasActiveTask: () -> Boolean, stopForeground: () -> Unit): String =
        synchronized(lock) {
            if (owner != null || hasActiveTask()) return@synchronized ""
            try {
                stopForeground()
                ""
            } catch (error: Throwable) {
                "\n（前台任务通知清理失败：${error.message}）"
            }
        }
}
