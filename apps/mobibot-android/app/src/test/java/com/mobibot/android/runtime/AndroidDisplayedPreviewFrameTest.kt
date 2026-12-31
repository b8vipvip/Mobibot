package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AndroidDisplayedPreviewFrameTest {
    @Test
    fun replacingFrameReturnsPreviousDisplayedFrameExactlyOnce() {
        val owner = AndroidDisplayedPreviewFrame<String>()
        assertNull(owner.replace("first"))
        assertEquals("first", owner.replace("second"))
        assertEquals("second", owner.replace("third"))
        assertEquals("third", owner.clear())
        assertNull(owner.clear())
    }

    @Test
    fun replacingWithSameInstanceDoesNotReturnItForPrematureDisposal() {
        val owner = AndroidDisplayedPreviewFrame<Any>()
        val frame = Any()
        assertNull(owner.replace(frame))
        assertNull(owner.replace(frame))
        assertEquals(frame, owner.clear())
    }

    @Test
    fun clearingThenReplacingStartsANewOwnershipCycle() {
        val owner = AndroidDisplayedPreviewFrame<String>()
        owner.replace("before-clear")
        assertEquals("before-clear", owner.clear())
        assertNull(owner.replace("after-clear"))
        assertEquals("after-clear", owner.clear())
    }
}
