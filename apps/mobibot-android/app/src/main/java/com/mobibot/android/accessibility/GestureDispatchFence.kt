package com.mobibot.android.accessibility

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

internal enum class GestureDispatchResult { COMPLETED, CANCELLED, REJECTED, UNKNOWN }

/** A queued dispatch is not a completed gesture. A timeout never turns into late success. */
internal class GestureDispatchReceipt {
    private val state = AtomicReference<GestureDispatchResult?>(null)
    private val terminal = CountDownLatch(1)

    internal fun resolve(result: GestureDispatchResult) {
        if (state.compareAndSet(null, result)) terminal.countDown()
    }

    fun markUnknown() = resolve(GestureDispatchResult.UNKNOWN)

    fun isPending(): Boolean = state.get() == null

    fun await(timeoutMs: Long): GestureDispatchResult {
        require(timeoutMs > 0)
        if (!terminal.await(timeoutMs, TimeUnit.MILLISECONDS)) markUnknown()
        return checkNotNull(state.get())
    }
}

/**
 * Maintain the exact outstanding gesture until Android actually reports a terminal
 * callback or the service connection is revoked/replaced. A timeout only ends the waiter;
 * it does not authorize dispatching another gesture over an unknown one.
 */
internal class GestureDispatchFence {
    private var active: GestureDispatchReceipt? = null

    @Synchronized
    fun begin(): GestureDispatchReceipt {
        check(active == null) { "上一 Android 手势尚未确认终态，拒绝覆盖" }
        return GestureDispatchReceipt().also { active = it }
    }

    @Synchronized
    fun hasOutstanding(): Boolean = active != null

    @Synchronized
    fun isCurrent(receipt: GestureDispatchReceipt): Boolean = active === receipt

    @Synchronized
    fun canDispatch(receipt: GestureDispatchReceipt): Boolean =
        active === receipt && receipt.isPending()

    @Synchronized
    fun finish(receipt: GestureDispatchReceipt, result: GestureDispatchResult) {
        if (active !== receipt) return
        // A terminal callback means the physical dispatch is no longer in
        // progress; release before waking the waiter for its next step.
        active = null
        receipt.resolve(result)
    }

    /** A feedback interruption is not evidence that Android ended the gesture. */
    @Synchronized
    fun interruptWaiter() {
        active?.markUnknown()
    }

    @Synchronized
    fun invalidate() {
        val receipt = active
        active = null
        receipt?.markUnknown()
    }
}
