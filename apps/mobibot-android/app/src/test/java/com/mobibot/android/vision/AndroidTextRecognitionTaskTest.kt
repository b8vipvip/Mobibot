package com.mobibot.android.vision

import com.google.android.gms.tasks.TaskCompletionSource
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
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
    fun releasesImmediatelyWhenMlKitTaskIsAlreadyComplete() {
        val source = TaskCompletionSource<String>()
        source.setResult("recognized")
        val released = AtomicBoolean(false)

        releaseAfterTaskCompletion(source.task) {
            released.set(true)
        }

        assertTrue(released.get())
    }
}
