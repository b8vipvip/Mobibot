package com.mobibot.android.vision

import com.google.android.gms.tasks.TaskCompletionSource
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidTextRecognitionTaskTest {
    @Test
    fun defersBitmapReleaseUntilMlKitTaskCompletes() {
        val source = TaskCompletionSource<String>()
        val released = AtomicBoolean(false)

        releaseAfterTaskCompletion(source.task) {
            released.set(true)
        }

        assertFalse(released.get())
        source.setResult("recognized")
        assertTrue(released.get())
    }

    @Test
    fun timedOutCallerCannotStartReplacementUntilNativeTaskCompletes() {
        val gate = AndroidVisionTaskGate()
        val old = checkNotNull(gate.tryAcquire())
        val task = TaskCompletionSource<String>()
        releaseAfterTaskCompletion(task.task) { old.close() }
        // Simulate the waiting caller leaving on timeout: the task still
        // owns its input and no new bitmap/task may accumulate.
        assertNull(gate.tryAcquire())
        task.setException(IllegalStateException("native failure"))
        val replacement = checkNotNull(gate.tryAcquire())
        assertFalse(old.close())
        assertNull(gate.tryAcquire())
        assertTrue(replacement.close())
        assertNotNull(gate.tryAcquire())
    }

    @Test
    fun completionBeforeWaitingReleasesOnlyItsOwnLease() {
        val gate = AndroidVisionTaskGate()
        val first = checkNotNull(gate.tryAcquire())
        val source = TaskCompletionSource<String>()
        source.setResult("done")
        releaseAfterTaskCompletion(source.task) { first.close() }
        val second = checkNotNull(gate.tryAcquire())
        assertFalse(first.close())
        assertNull(gate.tryAcquire())
        assertTrue(second.close())
    }

    @Test
    fun releasesImmediatelyWhenMlKitTaskIsAlreadyComplete() {
        val source = TaskCompletionSource<String>()
        source.setResult("recognized")
        val released = AtomicBoolean(false)

        releaseAfterTaskCompletion(source.task) {
            released.set(true)
        }

        assertTrue(released.get())
    }

    @Test
    fun outstandingVisionLeaseRejectsOcrBeforeScreenCapture() {
        val lease = checkNotNull(AndroidVisionTaskGateOwner.gate.tryAcquire())
        var captured = false
        try {
            assertThrows(IllegalStateException::class.java) {
                AndroidTextRecognition.recognizeCaptured(
                    { captured = true; byteArrayOf(1, 2, 3) }, "zh", 10,
                )
            }
            assertFalse(captured)
        } finally {
            lease.close()
        }
    }


    @Test
    fun captureFailureReleasesOcrVisionLease() {
        val failure = IllegalStateException("capture failed")
        val actual = assertThrows(IllegalStateException::class.java) {
            AndroidTextRecognition.recognizeCaptured({ throw failure }, "zh", 10)
        }
        assertTrue(actual === failure)
        val next = checkNotNull(AndroidVisionTaskGateOwner.gate.tryAcquire())
        assertTrue(next.close())
    }

}
