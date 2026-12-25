package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

class AndroidPythonInitializationGateTest {
    @Test
    fun concurrentHostsShareOneInitialization() {
        val gate = AndroidPythonInitializationGate()
        val ready = AtomicBoolean(false)
        val starts = AtomicInteger(0)
        val begin = CountDownLatch(1)
        val executor = Executors.newFixedThreadPool(8)
        try {
            val futures = (1..32).map {
                executor.submit {
                    check(begin.await(5, TimeUnit.SECONDS))
                    gate.ensureStarted(ready::get) {
                        starts.incrementAndGet()
                        Thread.sleep(20)
                        ready.set(true)
                    }
                    check(ready.get())
                }
            }
            begin.countDown()
            futures.forEach { it.get(5, TimeUnit.SECONDS) }
            assertEquals(1, starts.get())
            assertTrue(ready.get())
        } finally {
            executor.shutdownNow()
        }
    }

    @Test
    fun failedInitializationDoesNotPreventActualRetry() {
        val gate = AndroidPythonInitializationGate()
        var ready = false
        var attempts = 0
        try {
            gate.ensureStarted({ ready }) {
                attempts++
                throw IllegalStateException("startup failure")
            }
            throw AssertionError("Expected startup failure")
        } catch (expected: IllegalStateException) {
            assertEquals("startup failure", expected.message)
        }
        gate.ensureStarted({ ready }) {
            attempts++
            ready = true
        }
        gate.ensureStarted({ ready }) { throw AssertionError("Already started") }
        assertTrue(ready)
        assertEquals(2, attempts)
    }
}
