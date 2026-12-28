package com.mobibot.android.runtime

/** Process-scoped owner registry shared by Activities and the foreground service. */
internal class ProcessOwnerRegistry<T : Any> {
    @Volatile
    private var current: T? = null

    @Synchronized
    fun acquire(factory: () -> T): T = current ?: factory().also { current = it }

    @Synchronized
    fun release(expected: T): Boolean {
        if (current !== expected) return false
        current = null
        return true
    }

    @Synchronized
    fun peek(): T? = current
}
