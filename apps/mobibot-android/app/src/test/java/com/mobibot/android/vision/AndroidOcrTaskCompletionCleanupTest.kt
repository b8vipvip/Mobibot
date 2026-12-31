package com.mobibot.android.vision

import com.google.android.gms.tasks.TaskCompletionSource
import org.junit.Assert.assertEquals
import org.junit.Test

class AndroidOcrTaskCompletionCleanupTest {
    @Test
    fun inputResourcesAreNotReleasedUntilNativeTaskCompletes() {
        val source = TaskCompletionSource<String>()
        var releases = 0

        releaseAfterTaskCompletion(source.task) { releases++ }

        assertEquals(0, releases)
        source.setResult("recognized")
        assertEquals(1, releases)
    }

    @Test
    fun failedNativeTaskAlsoReleasesInputResourcesExactlyOnce() {
        val source = TaskCompletionSource<String>()
        var releases = 0

        releaseAfterTaskCompletion(source.task) { releases++ }

        source.setException(IllegalStateException("recognition failed"))
        assertEquals(1, releases)
    }

    @Test
    fun alreadyCompletedTaskReleasesImmediately() {
        val source = TaskCompletionSource<String>()
        source.setResult("recognized")
        var releases = 0

        releaseAfterTaskCompletion(source.task) { releases++ }

        assertEquals(1, releases)
    }
}
