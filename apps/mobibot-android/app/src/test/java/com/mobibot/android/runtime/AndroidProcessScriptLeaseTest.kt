package com.mobibot.android.runtime

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidProcessScriptLeaseTest {
    @Test
    fun concurrentActivitiesCannotBothAcquireScriptOwnership() {
        val lease = AndroidProcessScriptLease()
        val start = CountDownLatch(1)
        val done = CountDownLatch(2)
        val acquired = AtomicInteger(0)
        repeat(2) {
            Thread {
                try {
                    check(start.await(2, TimeUnit.SECONDS))
                    if (lease.tryAcquire(Any())) acquired.incrementAndGet()
                } finally {
                    done.countDown()
                }
            }.start()
        }
        start.countDown()
        assertTrue(done.await(5, TimeUnit.SECONDS))
        assertEquals(1, acquired.get())
    }

    @Test
    fun manualInputCannotOverlapScriptOrAnotherManualInput() {
        val lease = AndroidProcessScriptLease()
        val manual = Any()
        val script = Any()
        assertTrue(lease.tryAcquire(manual, script = false))
        assertTrue(lease.isHeld())
        assertFalse(lease.isScriptHeld())
        assertFalse(lease.tryAcquire(script))
        assertFalse(lease.tryAcquire(Any(), script = false))
        assertFalse(lease.release(script))
        assertTrue(lease.release(manual))
        assertTrue(lease.tryAcquire(script))
        assertTrue(lease.isScriptHeld())
        assertFalse(lease.tryAcquire(manual, script = false))
        assertTrue(lease.release(script))
        assertFalse(lease.isScriptHeld())
        assertFalse(lease.isHeld())
    }

    @Test
    fun wrongOwnerCannotReleaseAndRecoveryWaitsForActualTerminalRelease() {
        val lease = AndroidProcessScriptLease()
        val first = Any()
        val second = Any()
        var recovered = false
        assertTrue(lease.tryAcquire(first))
        assertFalse(lease.tryAcquire(second))
        assertFalse(lease.release(second))
        assertNull(lease.recoverIfIdle { recovered = true; "record" })
        assertFalse(recovered)
        assertTrue(lease.release(first))
        assertEquals("record", lease.recoverIfIdle { recovered = true; "record" })
        assertTrue(recovered)
        assertTrue(lease.tryAcquire(second))
    }

    @Test
    fun previewAndScreenReadCannotOverlapOtherActivitiesAndLateStopIsHarmless() {
        val lease = AndroidProcessScriptLease()
        val preview = Any()
        val screenshot = Any()
        val ocr = Any()
        val script = Any()
        assertTrue(lease.tryAcquire(preview, script = false))
        assertFalse(lease.isScriptHeld())
        assertFalse(lease.tryAcquire(screenshot, script = false))
        assertFalse(lease.tryAcquire(ocr, script = false))
        assertFalse(lease.tryAcquire(script))
        assertTrue(lease.release(preview))
        assertTrue(lease.tryAcquire(screenshot, script = false))
        assertFalse(lease.release(preview))
        assertFalse(lease.tryAcquire(script))
        assertTrue(lease.release(screenshot))
        assertTrue(lease.tryAcquire(script))
        assertFalse(lease.release(screenshot))
        assertTrue(lease.isScriptHeld())
        assertTrue(lease.release(script))
    }
}
