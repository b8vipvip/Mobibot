package com.mobibot.android.accessibility

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

internal class AndroidDisplayChangedException : IllegalStateException(
    "Android 逻辑屏幕尺寸已变化，拒绝旧坐标手势",
)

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
    private class SynchronousLease(var revoked: Boolean = false)
    private var synchronous: SynchronousLease? = null

    @Synchronized
    fun begin(): GestureDispatchReceipt {
        check(active == null) { "上一 Android 手势尚未确认终态，拒绝覆盖" }
        check(synchronous == null) { "已有 Android 输入正在提交，拒绝并发手势" }
        return GestureDispatchReceipt().also { active = it }
    }

    @Synchronized
    fun hasOutstanding(): Boolean = active != null || synchronous != null

    /** Reserve synchronous Android input against gestures and other input.
     *  The Binder operation runs outside the monitor; revocation marks the
     *  lease invalid but does not permit overlapping an in-flight call.
     */
    fun <T> withSynchronousInput(
        serviceCurrent: () -> Boolean,
        operation: (recheck: () -> Unit) -> T,
    ): T {
        val lease = synchronized(this) {
            check(active == null && synchronous == null) { "已有 Android 输入尚未结束，拒绝并发操作" }
            SynchronousLease().also { synchronous = it }
        }
        val recheck = {
            val current = synchronized(this) { synchronous === lease && !lease.revoked }
            check(current && serviceCurrent()) { "无障碍服务已变化，拒绝发送旧请求" }
        }
        try {
            recheck()
            return operation(recheck)
        } finally {
            synchronized(this) {
                if (synchronous === lease) synchronous = null
            }
        }
    }

    @Synchronized
    fun isCurrent(receipt: GestureDispatchReceipt): Boolean = active === receipt

    @Synchronized
    fun canDispatch(receipt: GestureDispatchReceipt): Boolean =
        active === receipt && receipt.isPending()

    /**
     * Verify the exact display measured by the caller immediately before the
     * Binder submission. A rejected preflight has not sent a gesture and may
     * release only its own receipt; a later Binder failure remains unknown.
     */
    fun requirePreflight(
        receipt: GestureDispatchReceipt,
        expectedSize: IntArray,
        currentSize: () -> IntArray,
        serviceCurrent: () -> Boolean,
    ) {
        try {
            check(serviceCurrent() && canDispatch(receipt)) { "无障碍服务已变化，未继续发送旧请求" }
            require(expectedSize.size == 2 && expectedSize.all { it > 0 }) { "预期屏幕尺寸无效" }
            if (!currentSize().contentEquals(expectedSize)) throw AndroidDisplayChangedException()
            check(serviceCurrent() && canDispatch(receipt)) { "无障碍服务已变化，未继续发送旧请求" }
        } catch (error: RuntimeException) {
            finish(receipt, GestureDispatchResult.REJECTED)
            throw error
        }
    }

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
        synchronous?.revoked = true
    }

    @Synchronized
    fun invalidate() {
        synchronous?.revoked = true
        val receipt = active
        active = null
        receipt?.markUnknown()
    }
}
