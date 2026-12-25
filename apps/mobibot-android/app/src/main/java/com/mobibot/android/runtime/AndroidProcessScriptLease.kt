package com.mobibot.android.runtime

/** One process-wide script owner prevents another Activity from recovering or replacing a live task. */
class AndroidProcessScriptLease {
    private var owner: Any? = null

    @Synchronized
    fun isHeld(): Boolean = owner != null

    @Synchronized
    fun tryAcquire(candidate: Any): Boolean {
        if (owner != null) return false
        owner = candidate
        return true
    }

    @Synchronized
    fun release(candidate: Any): Boolean {
        if (owner !== candidate) return false
        owner = null
        return true
    }

    @Synchronized
    fun <T> recoverIfIdle(recover: () -> T): T? {
        if (owner != null) return null
        return recover()
    }
}
