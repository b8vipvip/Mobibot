package com.mobibot.android.runtime

import java.io.File
import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidTaskJournalDirectorySyncTest {
    @Test
    fun api24And25KeepTheDocumentedFileOnlyDurabilityPath() {
        val directory = File("journal")
        var calls = 0
        AndroidTaskJournalDirectorySync.sync(directory, sdkInt = 24) { calls++ }
        AndroidTaskJournalDirectorySync.sync(directory, sdkInt = 25) { calls++ }
        assertEquals(0, calls)
    }

    @Test
    fun api26AndNewerSynchronizeTheDirectoryEntry() {
        val directory = File("journal")
        val synced = mutableListOf<File>()
        AndroidTaskJournalDirectorySync.sync(directory, sdkInt = 26) { synced += it }
        AndroidTaskJournalDirectorySync.sync(directory, sdkInt = 35) { synced += it }
        assertEquals(listOf(directory, directory), synced)
    }

    @Test
    fun directorySyncFailureFailsClosedWithRecoveryContext() {
        val error = assertThrows(IOException::class.java) {
            AndroidTaskJournalDirectorySync.sync(File("journal"), sdkInt = 26) {
                throw IOException("filesystem refused fsync")
            }
        }
        assertTrue(error.message!!.contains("旧备份仍保留"))
        assertTrue(error.cause is IOException)
    }
}
