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

    @Test
    fun rejectsBodyBeyondUtf8BudgetEvenWhenCharacterCountFits() {
        val session = UUID.randomUUID().toString()
        fun envelope(script: String): String = JSONObject()
            .put("session_id", session).put("name", "录制")
            .put("script_json", script).put("stop_reason", JSONObject.NULL).toString()
        val prefix = "{\"version\":1,\"name\":\"录制\",\"steps\":[{\"action\":\"text\",\"value\":\""
        val suffix = "\"}]}"
        val wide = prefix + "字".repeat(350_000) + suffix
        require(wide.length < AndroidScriptStore.MAX_SCRIPT_BYTES)
        require(wide.toByteArray(Charsets.UTF_8).size > AndroidScriptStore.MAX_SCRIPT_BYTES)
        assertThrows(IllegalArgumentException::class.java) {
            AndroidRecordingReviewReport.parse(envelope(wide))
        }
        val basic = """{"version":1,"name":"录制","steps":[]}"""
        val exact = basic + " ".repeat(
            AndroidScriptStore.MAX_SCRIPT_BYTES - basic.toByteArray(Charsets.UTF_8).size,
        )
        assertEquals(exact, AndroidRecordingReviewReport.parse(envelope(exact)).scriptJson)
        assertThrows(IllegalArgumentException::class.java) {
            AndroidRecordingReviewReport.parse(envelope(exact + " "))
        }
    }

    @Test
    fun rejectsExcessiveOrNonObjectRecordingSteps() {
        val session = UUID.randomUUID().toString()
        fun envelope(steps: String): String = JSONObject()
            .put("session_id", session).put("name", "录制")
            .put("script_json", """{"version":1,"name":"录制","steps":[$steps]}""")
            .put("stop_reason", JSONObject.NULL).toString()
        for (steps in listOf("null", "1", "[]", List(10_001) { "{}" }.joinToString(","))) {
            assertThrows(IllegalArgumentException::class.java) {
                AndroidRecordingReviewReport.parse(envelope(steps))
            }
        }
        val valid = List(10_000) { "{}" }.joinToString(",")
        assertEquals(session, AndroidRecordingReviewReport.parse(envelope(valid)).sessionId)
    }
}
