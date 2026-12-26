package com.mobibot.android.runtime

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidTaskCallbackGateTest {
    @Test
    fun callbacksAreRejectedAfterCloseAndCloseIsIdempotent() {
        val gate = AndroidTaskCallbackGate()
        val delivered = AtomicBoolean(false)
        assertTrue(gate.deliver { delivered.set(true) })
        assertTrue(delivered.get())
        gate.close()
        gate.close()
        assertFalse(gate.deliver { throw AssertionError("closed owner must not receive callbacks") })
    }

    @Test
    fun closeWaitsForAnInFlightCallbackAndPreventsLaterDelivery() {
        val gate = AndroidTaskCallbackGate()
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        val closeReturned = AtomicBoolean(false)
        val callbackThread = Thread {
            gate.deliver {
                entered.countDown()
                check(release.await(5, TimeUnit.SECONDS))
            }
        }
        val closeThread = Thread {
            gate.close()
            closeReturned.set(true)
        }
        callbackThread.start()
        assertTrue(entered.await(5, TimeUnit.SECONDS))
        closeThread.start()
        try {
            Thread.sleep(25)
            assertFalse(closeReturned.get())
        } finally {
            release.countDown()
            callbackThread.join(5_000)
            closeThread.join(5_000)
        }
        assertFalse(callbackThread.isAlive)
        assertFalse(closeThread.isAlive)
        assertTrue(closeReturned.get())
        assertFalse(gate.deliver { throw AssertionError("callback escaped close barrier") })
    }

    @Test
    fun callbackMayCloseItsOwnGateWithoutDeadlocking() {
        val gate = AndroidTaskCallbackGate()
        assertTrue(gate.deliver { gate.close() })
        assertFalse(gate.deliver { throw AssertionError("reentrant close must be terminal") })
    }
}
