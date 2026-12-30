package com.mobibot.android.runtime

/** Process-scoped owner registry shared by Activities and the foreground service. */
internal class ProcessOwnerRegistry<T : Any> {
    @Volatile
    private var current: T? = null

    @Synchronized
    fun acquire(factory: () -> T): T = current ?: factory().also { current = it }

    @Synchronized
    fun release(expected: T): Boolean = release(expected) {}

    /**
     * Retire an owner while holding the same monitor used by acquire().
     *
     * The retirement callback must finish before the slot becomes empty. Otherwise
     * a concurrent Activity/service could acquire the still-published owner after
     * its executor has already been shut down.
     */
    @Synchronized
    fun release(expected: T, retire: () -> Unit): Boolean {
        if (current !== expected) return false
        retire()
        current = null
        return true
    }

    @Synchronized
    fun peek(): T? = current
}
