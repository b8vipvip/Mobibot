package com.mobibot.android.runtime

/** Limit ancillary progress refreshes and bind notifications to a live service instance. */
internal class AndroidNotificationProgressGate<T : Any>(
    private val minimumIntervalMs: Long = 250L,
) {
    init { require(minimumIntervalMs > 0L) }
    private var owner: T? = null
    private var lastStatus: String? = null
    private var lastPublishedAt: Long? = null
    private var generation: Long = 0L

    @Synchronized
    fun activate(service: T) {
        generation++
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
        generation++
        owner = null
        lastStatus = null
        lastPublishedAt = null
    }

    @Synchronized
    fun publish(status: String, nowMillis: Long, emit: (T, String) -> Unit): Boolean {
        val active = owner ?: return false
        require(nowMillis >= 0L) { "通知单调时钟时间无效" }
        require(status.isNotBlank() && status.length <= 256 && status.none { it.isISOControl() }) {
            "通知状态必须是 1～256 个无控制字符的安全文本"
        }
        val activeGeneration = generation
        val previous = lastStatus
        if (status == previous) return false
        val last = lastPublishedAt
        val paused = status.startsWith("脚本已暂停：")
        val wasPaused = previous?.startsWith("脚本已暂停：") == true
        val stateChanged = previous != null && paused != wasPaused
        if (!stateChanged && last != null &&
            (nowMillis < last || nowMillis - last < minimumIntervalMs)) return false
        // Hold the same lock across dispatch, so clear/deactivate cannot race a
        // late notify into creating a standalone running-task notification.
        emit(active, status)
        // A reentrant callback may stop or replace the service while dispatching.
        // Do not resurrect rate-limit state belonging to the previous owner.
        if (owner === active && generation == activeGeneration) {
            lastStatus = status
            lastPublishedAt = nowMillis
        }
        return true
    }
}
