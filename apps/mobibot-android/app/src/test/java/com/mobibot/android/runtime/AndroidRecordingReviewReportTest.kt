package com.mobibot.android.runtime

import java.util.UUID
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidRecordingReviewReportTest {
    @Test
    fun interruptedResultPreservesExactSessionScriptAndWarning() {
        val session = UUID.randomUUID().toString()
        val script = """{"version":1,"name":"录制","steps":[]}"""
        val payload = JSONObject().put("session_id", session).put("name", "录制")
            .put("script_json", script).put("stop_reason", "部分录制，请检查").toString()
        val report = AndroidRecordingReviewReport.parse(payload)
        assertEquals(session, report.sessionId)
        assertEquals(script, report.scriptJson)
        assertEquals("部分录制，请检查", report.stopReason)
        val ordinary = JSONObject(payload).put("stop_reason", JSONObject.NULL).toString()
        assertNull(AndroidRecordingReviewReport.parse(ordinary).stopReason)
    }

    @Test
    fun rejectsCoercionWrongNameAndDuplicateEnvelopeKeys() {
        val session = UUID.randomUUID().toString()
        val script = """{"version":1,"name":"录制","steps":[]}"""
        val base = JSONObject().put("session_id", session).put("name", "录制")
            .put("script_json", script).put("stop_reason", JSONObject.NULL)
        for (changed in listOf(
            JSONObject(base.toString()).put("session_id", 1).toString(),
            JSONObject(base.toString()).put("name", "其他").toString(),
            JSONObject(base.toString()).put("stop_reason", true).toString(),
            base.toString().dropLast(1) + ",\"session_id\":\"$session\"}",
        )) {
            assertThrows(IllegalArgumentException::class.java) { AndroidRecordingReviewReport.parse(changed) }
        }
    }
}
