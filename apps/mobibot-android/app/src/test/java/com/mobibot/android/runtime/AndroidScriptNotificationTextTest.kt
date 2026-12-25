package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidScriptNotificationTextTest {
    @Test
    fun exposesOnlyNumericProgressAndFixedStatusNotPayloadContents() {
        val summary = AndroidScriptNotificationText.summarize(
            """{"type":"step_result","index":1,"total":3,"name":"PRIVATE_NAME","action":"tap_text","error":"PRIVATE_SCREEN_TEXT","value":"PRIVATE_VALUE"}"""
        )
        assertEquals("脚本执行进度：第 1/3 步，返回 Mobibot 查看。", summary)
        assertFalse(summary.contains("PRIVATE"))
        assertFalse(summary.contains("tap_text"))
        assertTrue(AndroidScriptNotificationText.summarize(
            """{"type":"breakpoint","index":2,"total":3,"name":"PRIVATE_NAME"}"""
        ).contains("已暂停：第 2/3 步"))
    }

    @Test
    fun malformedAndTransientEventsNeverExposeContent() {
        listOf(
            """{"type":"variables","value":"PRIVATE_VALUE"}""",
            """{"type":"step","index":"1","total":2,"name":"PRIVATE"}""",
            """{"type":"step","index":3,"total":2}""",
            """{"type":"step","index":1,"index":2,"total":2}""",
            """{"type":"step","index":true,"total":2}""",
            "PRIVATE_OTHER",
        ).forEach { event ->
            assertEquals(AndroidScriptNotificationText.DEFAULT_STATUS, AndroidScriptNotificationText.summarize(event))
        }
    }
}
