package com.mobibot.android.runtime

import java.io.File
import java.io.IOException
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.assertThrows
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
        val directory = Files.createTempDirectory("mobibot-draft-corrupt-active").toFile()
        try {
            val project = AndroidProjectBundle("draft-recovery", """{"version":1}""", emptyList())
            val store = AndroidProjectDraftStore(directory)
            store.save(project)
            val active = File(directory, "active.mobiproj")
            val backup = File(directory, ".active-draft.backup")
            assertTrue(active.copyTo(backup).exists())
            active.writeText("{invalid-json", Charsets.UTF_8)

            val restored = store.load()

            assertEquals(project.scriptContent, restored?.scriptContent)
            assertTrue(active.isFile)
            assertTrue(File(directory, ".active-draft.corrupt").isFile)
            assertFalse(backup.exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun keepsBothDraftFilesWhenNeitherActiveNorBackupIsValid() {
        val directory = Files.createTempDirectory("mobibot-draft-corrupt-both").toFile()
        try {
            val active = File(directory, "active.mobiproj")
            val backup = File(directory, ".active-draft.backup")
            active.writeText("{invalid-active", Charsets.UTF_8)
            backup.writeText("{invalid-backup", Charsets.UTF_8)

            val store = AndroidProjectDraftStore(directory)
            assertThrows(IOException::class.java) { store.load() }
            assertTrue(active.isFile)
            assertTrue(backup.isFile)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun saveRecoversValidBackupBeforeReplacingCorruptedActiveDraft() {
        val directory = Files.createTempDirectory("mobibot-draft-save-recovery").toFile()
        try {
            val original = AndroidProjectBundle("draft-save", """{"version":1}""", emptyList())
            val store = AndroidProjectDraftStore(directory)
            store.save(original)
            val active = File(directory, "active.mobiproj")
            val backup = File(directory, ".active-draft.backup")
            assertTrue(active.copyTo(backup).exists())
            active.writeText("{invalid-draft", Charsets.UTF_8)

            val replacement = AndroidProjectBundle("draft-save", """{"version":2}""", emptyList())
            store.save(replacement)

            assertEquals(replacement.scriptContent, store.load()?.scriptContent)
            assertTrue(File(directory, ".active-draft.corrupt").isFile)
            assertFalse(backup.exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun activeDraftAliasCannotOverwriteOrDeleteAnotherArchive() {
        val directory = Files.createTempDirectory("mobibot-draft-active-alias").toFile()
        try {
            val store = AndroidProjectDraftStore(directory)
            store.save(AndroidProjectBundle("previous", "{}", emptyList()))
            val active = File(directory, "active.mobiproj")
            val unrelated = File(directory, "other.mobiproj")
            assertTrue(active.renameTo(unrelated))
            val before = unrelated.readBytes().toList()
            Files.createSymbolicLink(active.toPath(), unrelated.toPath())
            assertThrows(IOException::class.java) { store.load() }
            assertThrows(IOException::class.java) {
                store.save(AndroidProjectBundle("new", "{}", emptyList()))
            }
            assertThrows(IOException::class.java) { store.clear() }
            assertEquals(before, unrelated.readBytes().toList())
            assertTrue(Files.isSymbolicLink(active.toPath()))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun backupAliasCannotRestoreAnotherArchive() {
        val directory = Files.createTempDirectory("mobibot-draft-backup-alias").toFile()
        try {
            val store = AndroidProjectDraftStore(directory)
            store.save(AndroidProjectBundle("previous", "{}", emptyList()))
            val active = File(directory, "active.mobiproj")
            val unrelated = File(directory, "other.mobiproj")
            assertTrue(active.renameTo(unrelated))
            val before = unrelated.readBytes().toList()
            val backup = File(directory, ".active-draft.backup")
            Files.createSymbolicLink(backup.toPath(), unrelated.toPath())
            assertThrows(IOException::class.java) { store.load() }
            assertThrows(IOException::class.java) { store.clear() }
            assertFalse(active.exists())
            assertEquals(before, unrelated.readBytes().toList())
            assertTrue(Files.isSymbolicLink(backup.toPath()))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun quarantiningCorruptedDraftCannotRemoveAliasedEvidence() {
        val directory = Files.createTempDirectory("mobibot-draft-quarantine-alias").toFile()
        try {
            val store = AndroidProjectDraftStore(directory)
            store.save(AndroidProjectBundle("previous", "{}", emptyList()))
            val active = File(directory, "active.mobiproj")
            val backup = active.copyTo(File(directory, ".active-draft.backup"))
            active.writeText("broken")
            val unrelated = File(directory, "evidence")
            unrelated.writeText("preserve")
            val quarantine = File(directory, ".active-draft.corrupt")
            Files.createSymbolicLink(quarantine.toPath(), unrelated.toPath())
            assertThrows(IOException::class.java) { store.load() }
            assertEquals("broken", active.readText())
            assertTrue(backup.isFile)
            assertEquals("preserve", unrelated.readText())
            assertTrue(Files.isSymbolicLink(quarantine.toPath()))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun oldActivityIdentityCannotLoadOrClearReplacementDraft() {
        val directory = Files.createTempDirectory("mobibot-exact-draft").toFile()
        try {
            val first = AndroidProjectDraftStore(directory)
            val second = AndroidProjectDraftStore(directory)
            val old = first.save(AndroidProjectBundle("old", """{"id":1}""", emptyList()))
            val next = second.save(AndroidProjectBundle("new", """{"id":2}""", emptyList()))
            assertTrue(old != next)
            assertThrows(IOException::class.java) { first.loadSnapshot(old) }
            assertFalse(first.clearExpected(old))
            assertEquals("new", second.loadSnapshot(next)?.project?.scriptName)
            assertTrue(second.clearExpected(next))
            assertNull(first.load())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun corruptActiveDraftIsNotOverwrittenByAnUnrelatedSave() {
        val directory = Files.createTempDirectory("mobibot-preserve-corrupt-draft").toFile()
        try {
            val store = AndroidProjectDraftStore(directory)
            val active = File(directory, "active.mobiproj")
            active.writeText("unreadable draft evidence")
            assertThrows(IOException::class.java) {
                store.save(AndroidProjectBundle("new", "{}", emptyList()))
            }
            assertEquals("unreadable draft evidence", active.readText())
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun preservedOrRestoredSnapshotRequiresExactOwnerToReplace() {
        val directory = Files.createTempDirectory("mobibot-draft-owned-save").toFile()
        try {
            val first = AndroidProjectDraftStore(directory)
            val second = AndroidProjectDraftStore(directory)
            val original = AndroidProjectBundle("original", """{"id":1}""", emptyList())
            val newer = AndroidProjectBundle("newer", """{"id":2}""", emptyList())
            val token = first.saveExpected(original, null)

            // A restart can recover repeatedly; reading is not a destructive claim.
            assertEquals(original.scriptContent, second.loadSnapshot(token)?.project?.scriptContent)
            assertEquals(original.scriptContent, first.loadSnapshot(token)?.project?.scriptContent)
            assertThrows(IOException::class.java) { second.saveExpected(newer, null) }
            assertEquals(token, first.loadSnapshot()?.sha256)

            val replacement = second.saveExpected(newer, token)
            assertThrows(IOException::class.java) { first.saveExpected(original, token) }
            assertFalse(first.clearExpected(token))
            assertEquals(newer.scriptContent, first.loadSnapshot(replacement)?.project?.scriptContent)
            assertTrue(second.clearExpected(replacement))
            assertNull(first.loadSnapshot())
        } finally {
            directory.deleteRecursively()
        }
    }
    @Test
    fun refusesDirectoryAtBackupPathWithoutDeletingCurrentDraft() {
        val directory = Files.createTempDirectory("mobibot-draft-backup-directory").toFile()
        try {
            val store = AndroidProjectDraftStore(directory)
            val token = store.saveExpected(AndroidProjectBundle("demo", "{}", emptyList()), null)
            val active = File(directory, "active.mobiproj")
            val before = active.readBytes().toList()
            val backup = File(directory, ".active-draft.backup")
            assertTrue(backup.mkdir())
            assertFalse(store.clearExpected(token))
            assertEquals(before, active.readBytes().toList())
            assertTrue(backup.isDirectory)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun repeatedDraftCorruptionPreservesBothQuarantinesAndBackup() {
        val directory = Files.createTempDirectory("mobibot-repeat-draft").toFile()
        try {
            val store = AndroidProjectDraftStore(directory)
            store.save(AndroidProjectBundle("demo", """{"steps":[]}""", emptyList()))
            val active = File(directory, "active.mobiproj")
            val backup = active.copyTo(File(directory, ".active-draft.backup"))
            val quarantine = File(directory, ".active-draft.corrupt")
            val previous = backup.readBytes().toList()
            active.writeText("new corrupted draft")
            quarantine.writeText("older corrupted draft")
            assertThrows(IOException::class.java) { store.load() }
            assertEquals("new corrupted draft", active.readText())
            assertEquals("older corrupted draft", quarantine.readText())
            assertEquals(previous, backup.readBytes().toList())
            assertTrue(quarantine.delete())
            assertTrue(quarantine.mkdir())
            assertThrows(IOException::class.java) { store.load() }
            assertTrue(quarantine.isDirectory)
            assertEquals("new corrupted draft", active.readText())
            assertEquals(previous, backup.readBytes().toList())
        } finally {
            directory.deleteRecursively()
        }
    }


    @Test
    fun danglingDraftAndBackupAliasesAreNotTreatedAsEmptySlots() {
        val directory = Files.createTempDirectory("mobibot-draft-dangling").toFile()
        try {
            val store = AndroidProjectDraftStore(directory)
            val missing = File(directory, "missing-target")
            val active = File(directory, "active.mobiproj")
            val project = AndroidProjectBundle("draft", "{}", emptyList())
            Files.createSymbolicLink(active.toPath(), missing.toPath())
            assertThrows(IOException::class.java) { store.saveExpected(project, null) }
            assertThrows(IOException::class.java) { store.save(project) }
            assertThrows(IOException::class.java) { store.clear() }
            assertTrue(Files.isSymbolicLink(active.toPath()))
            Files.delete(active.toPath())

            store.save(project)
            val preserved = active.readBytes().toList()
            val backup = File(directory, ".active-draft.backup")
            Files.createSymbolicLink(backup.toPath(), missing.toPath())
            assertThrows(IOException::class.java) { store.load() }
            assertThrows(IOException::class.java) { store.save(project) }
            assertThrows(IOException::class.java) { store.clear() }
            assertEquals(preserved, active.readBytes().toList())
            assertTrue(Files.isSymbolicLink(backup.toPath()))
            assertFalse(missing.exists())
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun rejectsExistingDirectoryAliasAndPreservesOriginalDraft() {
        val parent = Files.createTempDirectory("mobibot-draft-root-alias").toFile()
        try {
            val real = File(parent, "real")
            val original = AndroidProjectDraftStore(real)
            val digest = original.save(AndroidProjectBundle("original", "{}", emptyList()))
            val alias = File(parent, "alias")
            Files.createSymbolicLink(alias.toPath(), real.toPath())

            assertThrows(IOException::class.java) { AndroidProjectDraftStore(alias) }
            assertThrows(IOException::class.java) { AndroidProjectDraftStore(File(alias, "../real")) }
            assertEquals(digest, original.loadSnapshot()?.sha256)
            assertTrue(Files.isSymbolicLink(alias.toPath()))
        } finally {
            parent.deleteRecursively()
        }
    }

    @Test
    fun refusesDanglingDirectoryAliasBeforeCreatingAnyDraftDirectory() {
        val parent = Files.createTempDirectory("mobibot-draft-root-dangling").toFile()
        try {
            val missing = File(parent, "missing")
            val alias = File(parent, "alias")
            Files.createSymbolicLink(alias.toPath(), missing.toPath())
            assertThrows(IOException::class.java) { AndroidProjectDraftStore(alias) }
            assertThrows(IOException::class.java) { AndroidProjectDraftStore(File(alias, "child")) }
            assertTrue(Files.isSymbolicLink(alias.toPath()))
            assertFalse(missing.exists())
        } finally {
            parent.deleteRecursively()
        }
    }

    @Test
    fun rejectsRootReplacementDuringActivityLifetimeWithoutTouchingOtherDraft() {
        val parent = Files.createTempDirectory("mobibot-draft-root-replaced").toFile()
        try {
            val root = File(parent, "draft")
            val store = AndroidProjectDraftStore(root)
            val project = AndroidProjectBundle("original", "{}", emptyList())
            val token = store.save(project)
            val preservedRoot = File(parent, "preserved")
            assertTrue(root.renameTo(preservedRoot))

            val other = File(parent, "other")
            val otherStore = AndroidProjectDraftStore(other)
            val otherToken = otherStore.save(AndroidProjectBundle("other", "{}", emptyList()))
            val otherArchive = File(other, "active.mobiproj")
            val before = otherArchive.readBytes().toList()
            Files.createSymbolicLink(root.toPath(), other.toPath())

            assertThrows(IOException::class.java) { store.load() }
            assertThrows(IOException::class.java) { store.loadSnapshot(token) }
            assertThrows(IOException::class.java) { store.save(project) }
            assertThrows(IOException::class.java) { store.saveExpected(project, token) }
            assertThrows(IOException::class.java) { store.clear() }
            assertThrows(IOException::class.java) { store.clearExpected(otherToken) }
            assertEquals(before, otherArchive.readBytes().toList())
            assertEquals(token, AndroidProjectDraftStore(preservedRoot).loadSnapshot()?.sha256)
            assertTrue(Files.isSymbolicLink(root.toPath()))
        } finally {
            parent.deleteRecursively()
        }
    }

    @Test
    fun missingOrNonDirectoryRootAfterConstructionIsNotAnEmptyDraft() {
        val parent = Files.createTempDirectory("mobibot-draft-root-missing").toFile()
        try {
            val root = File(parent, "draft")
            val store = AndroidProjectDraftStore(root)
            assertNull(store.load())
            assertTrue(root.delete())
            assertThrows(IOException::class.java) { store.load() }
            assertThrows(IOException::class.java) { store.clear() }
            assertFalse(root.exists())
            root.writeText("preserve")
            assertThrows(IOException::class.java) { store.load() }
            assertThrows(IOException::class.java) {
                store.saveExpected(AndroidProjectBundle("draft", "{}", emptyList()), null)
            }
            assertEquals("preserve", root.readText())
        } finally {
            parent.deleteRecursively()
        }
    }
}
