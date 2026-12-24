package com.mobibot.android.runtime

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidProjectDraftStoreTest {
    @Test
    fun savesAndRestoresProjectWithAssets() {
        val directory = Files.createTempDirectory("mobibot-draft").toFile()
        try {
            val project = AndroidProjectBundle(
                "登录流程",
                """{"version":1,"name":"登录流程","steps":[]}""",
                listOf(AndroidProjectAsset("按钮", ".png", byteArrayOf(1, 2, 3, 4))),
            )
            val store = AndroidProjectDraftStore(directory)

            store.save(project)

            val restored = store.load()
            assertEquals(project.scriptName, restored?.scriptName)
            assertEquals(project.scriptContent, restored?.scriptContent)
            assertEquals(project.assets.single().name, restored?.assets?.single()?.name)
            assertEquals(
                project.assets.single().content.toList(),
                restored?.assets?.single()?.content?.toList(),
            )
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun recoversBackupWhenPreviousWriteWasInterrupted() {
        val directory = Files.createTempDirectory("mobibot-draft-recovery").toFile()
        try {
            val project = AndroidProjectBundle("demo", """{"steps":[]}""", emptyList())
            val store = AndroidProjectDraftStore(directory)
            store.save(project)
            val active = File(directory, "active.mobiproj")
            val backup = File(directory, ".active-draft.backup")
            assertTrue(active.renameTo(backup))

            assertEquals(project.scriptContent, store.load()?.scriptContent)
            assertTrue(active.isFile)
            assertFalse(backup.exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun clearRemovesDraftAndReturnsNullOnLoad() {
        val directory = Files.createTempDirectory("mobibot-draft-clear").toFile()
        try {
            val store = AndroidProjectDraftStore(directory)
            store.save(AndroidProjectBundle("demo", """{"steps":[]}""", emptyList()))

            assertTrue(store.clear())
            assertNull(store.load())
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun restoresValidatedBackupWhenActiveDraftIsCorruptedAndPreservesEvidence() {
        val project = AndroidProjectBundle("draft-recovery", """{"version":1}""", emptyList())
        store.save(project)
        val active = File(root, "drafts/active.mobiproj")
        val backup = File(root, "drafts/.active-draft.backup")
        assertTrue(active.copyTo(backup).exists())
        active.writeText("{invalid-json", Charsets.UTF_8)

        val restored = store.load()

        assertEquals(project.scriptContent, restored?.scriptContent)
        assertTrue(active.isFile)
        assertTrue(File(root, "drafts/.active-draft.corrupt").isFile)
        assertFalse(backup.exists())
    }

    @Test
    fun keepsBothDraftFilesWhenNeitherActiveNorBackupIsValid() {
        val active = File(root, "drafts/active.mobiproj")
        val backup = File(root, "drafts/.active-draft.backup")
        active.writeText("{invalid-active", Charsets.UTF_8)
        backup.writeText("{invalid-backup", Charsets.UTF_8)

        assertThrows(IOException::class.java) { store.load() }
        assertTrue(active.isFile)
        assertTrue(backup.isFile)
    }

}
