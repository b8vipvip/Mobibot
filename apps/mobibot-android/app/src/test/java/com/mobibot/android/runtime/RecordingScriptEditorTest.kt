package com.mobibot.android.runtime

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordingScriptEditorTest {
    private val source = """
        {
          "version": 1,
          "name": "录制测试",
          "steps": [
            {"action": "wait", "params": {"seconds": 0.4}},
            {"action": "tap", "params": {"x": 10, "y": 20}},
            {"action": "text", "params": {"value": "hello"}}
          ]
        }
    """.trimIndent()

    @Test
    fun describesStepsInOriginalOrder() {
        val steps = RecordingScriptEditor.describe(source)
        assertEquals(listOf("wait", "tap", "text"), steps.map { it.action })
        assertTrue(steps.first().isWait)
        assertFalse(steps[1].isWait)
        assertTrue(steps[0].description.contains("0.4"))
    }

    @Test
    fun deletesOnlySelectedStepAndKeepsDocumentMetadata() {
        val edited = JSONObject(RecordingScriptEditor.deleteStep(source, 1))
        assertEquals("录制测试", edited.getString("name"))
        val steps = edited.getJSONArray("steps")
        assertEquals(2, steps.length())
        assertEquals("wait", steps.getJSONObject(0).getString("action"))
        assertEquals("text", steps.getJSONObject(1).getString("action"))
    }

    @Test
    fun updatesOnlyWaitDuration() {
        val edited = JSONObject(RecordingScriptEditor.updateWaitSeconds(source, 0, 1.25))
        val wait = edited.getJSONArray("steps").getJSONObject(0)
        assertEquals(1.25, wait.getJSONObject("params").getDouble("seconds"), 0.0001)
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesToUpdateDurationOfNonWaitStep() {
        RecordingScriptEditor.updateWaitSeconds(source, 1, 1.0)
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesInvalidDuration() {
        RecordingScriptEditor.updateWaitSeconds(source, 0, Double.NaN)
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesOutOfRangeStepDeletion() {
        RecordingScriptEditor.deleteStep(source, 9)
    }
}
