package com.mobibot.android.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidVisionTaskGateTest {
    @Test
    fun onlyOneNativeOcrLeaseCanBeActiveAtATime() {
        val gate = AndroidVisionTaskGate()

        val first = gate.tryAcquire()
        assertNotNull(first)
        assertNull(gate.tryAcquire())

        assertTrue(first!!.close())
        assertNotNull(gate.tryAcquire())
    }

    @Test
    fun concurrentAcquisitionGrantsExactlyOneLease() {
        val gate = AndroidVisionTaskGate()
        val ready = java.util.concurrent.CountDownLatch(8)
        val start = java.util.concurrent.CountDownLatch(1)
        val acquired = java.util.Collections.synchronizedList(
            mutableListOf<AndroidVisionTaskGate.Lease>()
        )
        val workers = List(8) {
            Thread {
                ready.countDown()
                check(start.await(2, java.util.concurrent.TimeUnit.SECONDS))
                gate.tryAcquire()?.let(acquired::add)
            }.apply { start() }
        }

        assertTrue(ready.await(2, java.util.concurrent.TimeUnit.SECONDS))
        start.countDown()
        workers.forEach { it.join(2_000) }
        assertTrue(workers.none { it.isAlive })
        assertEquals(1, acquired.size)
        assertTrue(acquired.single().close())
    }

    @Test
    fun closingOldLeaseCannotReleaseNewLeaseAndCloseIsIdempotent() {
        val gate = AndroidVisionTaskGate()
        val first = gate.tryAcquire()!!

        assertTrue(first.close())
        val second = gate.tryAcquire()!!
        assertFalse(first.close())
        assertNull(gate.tryAcquire())

        assertTrue(second.close())
        assertFalse(second.close())
        assertNotNull(gate.tryAcquire())
    }
}
