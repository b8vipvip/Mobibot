package com.mobibot.android.runtime

/** One process-wide device-action owner prevents another Activity from overlapping script and manual input. */
class AndroidProcessScriptLease {
    private var owner: Any? = null
    private var scriptOwned = false

    @Synchronized
    fun isHeld(): Boolean = owner != null

    @Synchronized
    fun isScriptHeld(): Boolean = owner != null && scriptOwned

    @Synchronized
    fun tryAcquire(candidate: Any, script: Boolean = true): Boolean {
        if (owner != null) return false
        owner = candidate
        scriptOwned = script
        return true
    }

    @Synchronized
    fun release(candidate: Any): Boolean {
        if (owner !== candidate) return false
        owner = null
        scriptOwned = false
        return true
    }

    @Synchronized
    fun <T> recoverIfIdle(recover: () -> T): T? {
        if (owner != null) return null
        return recover()
    }
}
