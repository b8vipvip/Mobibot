package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidRetiredRecordingSessionsTest {
    @Test
    fun metadataOnlyAndExactIdentity() {
        val id = "a1234567-1234-1234-1234-123456789abc"
        assertEquals(listOf(id), AndroidRetiredRecordingSessions.parse("""{"sessions":["$id"]}"""))
        assertEquals(emptyList<String>(), AndroidRetiredRecordingSessions.parse("""{"sessions":[]}"""))
        for (raw in listOf(
            """{"sessions":["$id","$id"]}""",
            """{"sessions":["$id"],"events":[]}""",
            """{"sessions":[3]}""",
            """{"sessions":["not-an-id"]}""",
        )) assertThrows(IllegalArgumentException::class.java) {
            AndroidRetiredRecordingSessions.parse(raw)
        }
    }
}
