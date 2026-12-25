package com.mobibot.android.runtime

import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit

/** Bounded per-coordinator work queue with a separate shutdown policy for reserved tasks. */
internal class AndroidPendingTaskQueue(
    private val isClosed: () -> Boolean,
    private val maximumPending: Int = 32,
) {
    init {
        require(maximumPending in 1..4096)
    }

    private val executor = ThreadPoolExecutor(
        1, 1, 0L, TimeUnit.MILLISECONDS,
        // One extra slot belongs exclusively to the terminal cleanup.
        ArrayBlockingQueue<Runnable>(maximumPending + 1),
        ThreadPoolExecutor.AbortPolicy(),
    )

    /** Reserved device/journal ownership must drain and release even after close. */
    @Synchronized
    fun execute(command: () -> Unit) {
        submit(command)
    }

    /** Unreserved inspection/recording requests must not start after the Activity closes. */
    @Synchronized
    fun executeIfOpen(command: () -> Unit) {
        submit { if (!isClosed()) command() }
    }

    private fun submit(command: () -> Unit) {
        if (executor.isShutdown || executor.queue.size >= maximumPending) {
            throw RejectedExecutionException("Android 工作队列已关闭或已满")
        }
        executor.execute { command() }
    }

    /** Schedule one terminal action behind accepted work, including a saturated normal queue. */
    @Synchronized
    fun shutdown(afterDrain: (() -> Unit)? = null) {
        if (executor.isShutdown) return
        try {
            if (afterDrain != null) executor.execute { afterDrain() }
        } finally {
            executor.shutdown()
        }
    }
    fun awaitTermination(timeout: Long, unit: TimeUnit): Boolean = executor.awaitTermination(timeout, unit)
}
