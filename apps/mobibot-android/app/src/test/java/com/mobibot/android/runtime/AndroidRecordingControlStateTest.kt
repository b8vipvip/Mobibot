package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidRecordingControlStateTest {
    @Test
    fun recreatesControlsFromStatusNotThePreviousView() {
        val idle = AndroidRecordingControlState.parse("""{"status":"idle"}""")
        val recording = AndroidRecordingControlState.parse("""{"status":"recording"}""")
        val paused = AndroidRecordingControlState.parse("""{"status":"paused"}""")
        val review = AndroidRecordingControlState.parse("""{"status":"review"}""")
        assertTrue(idle.startEnabled)
        assertFalse(idle.stopEnabled)
        assertFalse(recording.startEnabled)
        assertTrue(recording.pauseEnabled)
        assertTrue(recording.stopEnabled)
        assertTrue(paused.resumeEnabled)
        assertFalse(paused.pauseEnabled)
        assertTrue(review.stopEnabled)
        assertFalse(review.startEnabled)
        assertEquals(AndroidRecordingControlState.REVIEW, review)
    }

    @Test
    fun rejectsAmbiguousOrContentBearingStatus() {
        for (payload in listOf(
            """{"status":"recording","status":"idle"}""",
            """{"status":"idle","events":[]}""",
            """{"status":true}""",
            """{"status":"unknown"}""",
        )) {
            assertThrows(IllegalArgumentException::class.java) {
                AndroidRecordingControlState.parse(payload)
            }
        }
    }
}
