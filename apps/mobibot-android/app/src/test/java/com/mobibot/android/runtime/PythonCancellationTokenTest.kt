package com.mobibot.android.runtime

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PythonCancellationTokenTest {
    @Test
    fun tokenStartsNotCancelled() {
        assertFalse(PythonCancellationToken().isCancelled())
    }

    @Test
    fun cancelIsVisibleAndIdempotent() {
        val token = PythonCancellationToken()

        token.cancel()
        token.cancel()

        assertTrue(token.isCancelled())
    }
}
