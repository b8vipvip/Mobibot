package com.mobibot.android.runtime

/** Limit ancillary progress refreshes and bind notifications to a live service instance. */
internal class AndroidNotificationProgressGate<T : Any>(
    private val minimumIntervalMs: Long = 250L,
) {
    init { require(minimumIntervalMs > 0L) }
    private var owner: T? = null
    private var lastStatus: String? = null
    private var lastPublishedAt: Long? = null

    @Synchronized
    fun activate(service: T) {
        owner = service
        lastStatus = null
        lastPublishedAt = null
    }

    @Synchronized
    fun deactivate(service: T) {
        if (owner === service) clear()
    }

    @Synchronized
    fun clear() {
        owner = null
        lastStatus = null
        lastPublishedAt = null
    }

    @Synchronized
    fun publish(status: String, nowMillis: Long, emit: (T, String) -> Unit): Boolean {
        val active = owner ?: return false
        val previous = lastStatus
        if (status == previous) return false
        val last = lastPublishedAt
        val paused = status.startsWith("脚本已暂停：")
        val wasPaused = previous?.startsWith("脚本已暂停：") == true
        val stateChanged = previous != null && paused != wasPaused
        if (!stateChanged && last != null && nowMillis >= last &&
            nowMillis - last < minimumIntervalMs) return false
        // Hold the same lock across dispatch, so clear/deactivate cannot race a
        // late notify into creating a standalone running-task notification.
        emit(active, status)
        lastStatus = status
        lastPublishedAt = nowMillis
        return true
    }
}
