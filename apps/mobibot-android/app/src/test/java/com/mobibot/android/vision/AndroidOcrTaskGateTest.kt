package com.mobibot.android.vision

import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidOcrTaskGateTest {
    @Test
    fun onlyOneNativeOcrLeaseCanBeActiveAtATime() {
        val gate = AndroidOcrTaskGate()

        val first = gate.tryAcquire()
        assertNotNull(first)
        assertNull(gate.tryAcquire())

        assertTrue(first!!.close())
        assertNotNull(gate.tryAcquire())
    }

    @Test
    fun closingOldLeaseCannotReleaseNewLeaseAndCloseIsIdempotent() {
        val gate = AndroidOcrTaskGate()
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
