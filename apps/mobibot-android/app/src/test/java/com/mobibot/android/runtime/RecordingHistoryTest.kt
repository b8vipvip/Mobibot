package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordingHistoryTest {
    @Test
    fun undoDeleteAndInsertAtHeadOfEmptyScript() {
        val source = """{"version":1,"name":"历史测试","steps":[{"action":"wait","params":{"seconds":1}}]}"""
        val history = RecordingHistory("示例", source)
        history.commit(RecordingScriptEditor.deleteStep(source, 0))
        assertTrue(RecordingScriptEditor.describe(history.current).isEmpty())
        history.undo()
        assertEquals(source, history.current)
        history.redo()
        history.commit(RecordingScriptEditor.insertStep(history.current, 0, "wait", """{"seconds":2}"""))
        assertEquals("wait", RecordingScriptEditor.describe(history.current).single().action)
    }

    @Test
    fun noOpPreservesRedoAndNewBranchDiscardsIt() {
        val history = RecordingHistory("测试", "a")
        history.commit("b")
        history.undo()
        history.commit("a")
        assertTrue(history.canRedo)
        history.commit("c")
        assertFalse(history.canRedo)
        history.redo()
        assertEquals("c", history.current)
        assertFalse(RecordingHistory("新会话", "d").canUndo)
    }

    @Test
    fun boundedHistoryAlwaysKeepsCurrent() {
        val history = RecordingHistory("测试", "0")
        repeat(25) { history.commit((it + 1).toString()) }
        repeat(30) { history.undo() }
        assertEquals("5", history.current)
        history.commit("x".repeat(2_000_001))
        assertFalse(history.canUndo)
        assertEquals(2_000_001, history.current.length)
    }
}
