package com.mobibot.android.runtime

/** Serialize asynchronous UI callback delivery with permanent owner shutdown. */
internal class AndroidTaskCallbackGate {
    private val lock = Any()
    private var closed = false

    /**
     * Run a callback only while its owner is live. The callback is serialized
     * with close(), so close() returning guarantees no callback remains in flight.
     */
    fun deliver(callback: () -> Unit): Boolean = synchronized(lock) {
        if (closed) return@synchronized false
        callback()
        true
    }

    fun close() {
        synchronized(lock) { closed = true }
    }
}
