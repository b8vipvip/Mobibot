package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidScriptForegroundGuardTest {
    @Test
    fun assetValidationRunsBeforeForegroundStartup() {
        val calls = mutableListOf<String>()
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScriptForegroundGuard.prepare(
                hasActiveTask = { false },
                readAssets = { calls += "assets"; throw IllegalArgumentException("invalid") },
                startForeground = { calls += "start" },
                stopForeground = { calls += "stop" },
            )
        }
        assertEquals(listOf("assets"), calls)
    }

    @Test
    fun activeTaskPreventsInterferingWithExistingForeground() {
        val calls = mutableListOf<String>()
        assertThrows(IllegalStateException::class.java) {
            AndroidScriptForegroundGuard.prepare(
                hasActiveTask = { true },
                readAssets = { calls += "assets"; "[]" },
                startForeground = { calls += "start" },
                stopForeground = { calls += "stop" },
            )
        }
        assertTrue(calls.isEmpty())
    }

    @Test
    fun startupFailureCleansPartialNotificationAndPropagatesOriginalError() {
        val calls = mutableListOf<String>()
        val error = assertThrows(IllegalStateException::class.java) {
            AndroidScriptForegroundGuard.prepare(
                hasActiveTask = { false },
                readAssets = { calls += "assets"; "[]" },
                startForeground = { calls += "start"; throw IllegalStateException("start failed") },
                stopForeground = { calls += "stop"; throw IllegalStateException("cleanup failed") },
            )
        }
        assertEquals("start failed", error.message)
        assertEquals(1, error.suppressed.size)
        assertEquals(listOf("assets", "start", "stop"), calls)
    }

    @Test
    fun cleanupErrorDoesNotThrowOrInterruptTerminalUi() {
        fun prepare() = AndroidScriptForegroundGuard.prepare({ false }, { "[]" }, {}, {})
        assertEquals("", AndroidScriptForegroundGuard.finish(prepare()) {})
        assertTrue(AndroidScriptForegroundGuard.finish(prepare()) {
            throw IllegalStateException("cleanup failed")
        }.contains("cleanup failed"))
    }

    @Test
    fun activeTaskAppearingDuringAssetReadPreventsForegroundStartup() {
        val calls = mutableListOf<String>()
        var active = false
        assertThrows(IllegalStateException::class.java) {
            AndroidScriptForegroundGuard.prepare(
                hasActiveTask = { active },
                readAssets = { active = true; calls += "assets"; "[]" },
                startForeground = { calls += "start" },
                stopForeground = { calls += "stop" },
            )
        }
        assertEquals(listOf("assets"), calls)
    }

    @Test
    fun staleTerminalAndActivityCleanupCannotStopReplacementOwner() {
        val calls = mutableListOf<String>()
        fun prepare() = AndroidScriptForegroundGuard.prepare(
            { false }, { "[]" }, { calls += "start" }, { calls += "stop" }
        )
        val first = prepare()
        try {
            assertThrows(IllegalStateException::class.java) { prepare() }
            assertEquals("", AndroidScriptForegroundGuard.cleanupUnowned({ false }) { calls += "orphan" })
            assertEquals("", AndroidScriptForegroundGuard.finish(first) { calls += "first-stop" })
            val second = prepare()
            try {
                AndroidScriptForegroundGuard.finish(first) { calls += "stale-stop" }
                AndroidScriptForegroundGuard.cleanupUnowned({ false }) { calls += "orphan" }
                assertEquals(listOf("start", "first-stop", "start"), calls)
            } finally {
                AndroidScriptForegroundGuard.finish(second) { calls += "second-stop" }
            }
            assertEquals(listOf("start", "first-stop", "start", "second-stop"), calls)
        } finally {
            AndroidScriptForegroundGuard.finish(first) { calls += "cleanup" }
        }
    }

}
