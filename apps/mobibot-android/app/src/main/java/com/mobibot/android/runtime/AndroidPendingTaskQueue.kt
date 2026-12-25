package com.mobibot.android.runtime

import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit

/** Bounded per-coordinator work queue with a separate shutdown policy for reserved tasks. */
internal class AndroidPendingTaskQueue(
    private val isClosed: () -> Boolean,
    maximumPending: Int = 32,
) {
    private val executor = ThreadPoolExecutor(
        1, 1, 0L, TimeUnit.MILLISECONDS,
        ArrayBlockingQueue<Runnable>(maximumPending),
        ThreadPoolExecutor.AbortPolicy(),
    )

    /** Reserved device/journal ownership must drain and release even after close. */
    fun execute(command: () -> Unit) {
        executor.execute { command() }
    }

    /** Unreserved inspection/recording requests must not start after the Activity closes. */
    fun executeIfOpen(command: () -> Unit) {
        executor.execute {
            if (!isClosed()) command()
        }
    }

    fun shutdown() = executor.shutdown()
    fun awaitTermination(timeout: Long, unit: TimeUnit): Boolean = executor.awaitTermination(timeout, unit)
}
