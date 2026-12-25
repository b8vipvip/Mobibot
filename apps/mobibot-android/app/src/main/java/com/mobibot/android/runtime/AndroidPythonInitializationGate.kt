package com.mobibot.android.runtime

/** Serialize the process-global runtime check and startup across distinct Activity hosts. */
internal class AndroidPythonInitializationGate {
    @Synchronized
    fun ensureStarted(isStarted: () -> Boolean, start: () -> Unit) {
        if (!isStarted()) start()
    }
}
