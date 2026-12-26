package com.mobibot.android.runtime

/**
 * One latest pending frame per preview session. The consumer owns a taken frame;
 * the mailbox disposes only frames that were replaced or never delivered.
 */
internal class AndroidLatestPreviewFrame<T : Any>(private val dispose: (T) -> Unit) {
    private val lock = Any()
    private var generation = 0L
    private var active = false
    private var scheduled = false
    private var closed = false
    private var pending: T? = null

    fun begin(): Long {
        val (session, discarded) = synchronized(lock) {
            check(!closed) { "预览帧邮箱已关闭，不能启动新会话" }
            check(generation < Long.MAX_VALUE) { "预览会话序号已耗尽" }
            generation++
            val old = pending
            pending = null
            scheduled = false
            active = true
            generation to old
        }
        discarded?.let(::discard)
        return session
    }

    fun isActive(session: Long): Boolean = synchronized(lock) {
        active && generation == session
    }

    /**
     * Returns true only when a new UI drain must be scheduled. Replaced/stale
     * frames never join an unbounded Handler queue.
     */
    fun offer(session: Long, frame: T): Boolean {
        val (schedule, discarded) = synchronized(lock) {
            if (closed || !active || generation != session) {
                false to frame
            } else {
                val old = pending
                pending = frame
                val needsDrain = !scheduled
                scheduled = true
                needsDrain to old.takeUnless { it === frame }
            }
        }
        discarded?.let(::discard)
        return schedule
    }

    fun take(session: Long): T? = synchronized(lock) {
        if (!active || generation != session) return@synchronized null
        val frame = pending
        pending = null
        scheduled = false
        frame
    }

    /** Late terminal callbacks must not stop a replacement session. */
    fun finish(session: Long): Boolean {
        val (finished, discarded) = synchronized(lock) {
            if (closed || !active || generation != session) {
                false to null
            } else {
                val old = pending
                pending = null
                scheduled = false
                active = false
                true to old
            }
        }
        discarded?.let(::discard)
        return finished
    }

    fun close() {
        val discarded = synchronized(lock) {
            closed = true
            val old = pending
            pending = null
            scheduled = false
            active = false
            old
        }
        discarded?.let(::discard)
    }

    private fun discard(frame: T) {
        // Cleanup failure cannot retain a stale frame or reopen a closed session.
        runCatching { dispose(frame) }
    }
}
