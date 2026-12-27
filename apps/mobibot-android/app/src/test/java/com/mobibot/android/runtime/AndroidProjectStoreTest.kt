package com.mobibot.android.runtime

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.assertThrows
import org.junit.Before
import org.junit.Test

class AndroidProjectStoreTest {
    private lateinit var root: File
    private lateinit var store: AndroidProjectStore

    @Before
    fun setUp() {
        root = createTempDir(prefix = "mobibot-projects-")
        store = AndroidProjectStore(File(root, "projects"))
    }

    @After
    fun tearDown() {
        root.deleteRecursively()
    }

    @Test
    fun rejectsSymbolicLinkAndDanglingLinkAsStorageRootBeforeCreatingFiles() {
        val target = File(root, "real-projects")
        assertTrue(target.mkdir())
        val alias = File(root, "projects-alias")
        Files.createSymbolicLink(alias.toPath(), target.toPath())
        assertThrows(IOException::class.java) { AndroidProjectStore(alias) }
        assertTrue(Files.isSymbolicLink(alias.toPath()))
        assertTrue(target.list().orEmpty().isEmpty())

        val dangling = File(root, "dangling-projects")
        Files.createSymbolicLink(dangling.toPath(), File(root, "not-created").toPath())
        assertThrows(IOException::class.java) { AndroidProjectStore(dangling) }
        assertTrue(Files.isSymbolicLink(dangling.toPath()))
        assertFalse(File(root, "not-created").exists())
    }

    @Test
    fun savesListsLoadsAndDeletesCompleteProject() {
        val project = AndroidProjectBundle(
            "自动登录",
            """{"version":1,"name":"自动登录","steps":[]}""",
            listOf(AndroidProjectAsset("登录按钮", ".png", byteArrayOf(1, 2, 3))),
        )
        val saved = store.save(project)

        assertEquals("自动登录", saved.name)
        assertEquals("自动登录.mobiproj", saved.fileName)
        assertEquals(project.scriptContent, store.load("自动登录").scriptContent)
        assertEquals(project.assets[0].content.toList(), store.load("自动登录").assets[0].content.toList())
        assertEquals(listOf("自动登录"), store.list().map { it.name })
        assertTrue(store.delete("自动登录"))
        assertTrue(store.list().isEmpty())
        assertFalse(File(root, "projects/自动登录.mobiproj").exists())
    }

    @Test
    fun overwritesExistingProjectAsSingleAtomicStoreEntry() {
        store.save(AndroidProjectBundle("demo", """{"version":1}""", emptyList()))
        val updated = AndroidProjectBundle(
            "demo",
            """{"version":1,"updated":true}""",
            listOf(AndroidProjectAsset("icon", ".webp", byteArrayOf(9, 8, 7))),
        )
        store.save(updated)

        val restored = store.load("demo")
        assertEquals(updated.scriptContent, restored.scriptContent)
        assertEquals(updated.assets.single().content.toList(), restored.assets.single().content.toList())
        assertEquals(1, store.list().size)
    }

    @Test
    fun importsAndExportsPortableProjectArchive() {
        val project = AndroidProjectBundle(
            "sample", """{"version":1,"steps":[]}""",
            listOf(AndroidProjectAsset("target", ".jpg", byteArrayOf(4, 5, 6))),
        )
        val archive = ByteArrayOutputStream()
        AndroidProjectArchive.write(archive, project)

        store.import(ByteArrayInputStream(archive.toByteArray()))
        val exported = ByteArrayOutputStream()
        store.export("sample", exported)
        val restored = AndroidProjectArchive.read(ByteArrayInputStream(exported.toByteArray()))

        assertEquals(project.scriptContent, restored.scriptContent)
        assertEquals(project.assets.single().content.toList(), restored.assets.single().content.toList())
    }

    @Test
    fun rejectsUnsafeProjectNames() {
        listOf("../escape", "a/b", "has space", "name.mobiproj", "").forEach { name ->
            try {
                store.save(AndroidProjectBundle(name, "{}", emptyList()))
                throw AssertionError("Expected unsafe project name to be rejected: $name")
            } catch (_: IllegalArgumentException) {
                // Expected validation failure.
            }
        }
        assertTrue(store.list().isEmpty())
    }
    @Test
    fun restoresProjectWhenProcessStopsAfterMovingActiveFileToBackup() {
        val project = AndroidProjectBundle("recover-me", """{"version":1,"steps":[]}""", emptyList())
        store.save(project)
        val active = File(root, "projects/recover-me.mobiproj")
        val backup = File(root, "projects/.recover-me.mobiproj.backup")
        assertTrue(active.renameTo(backup))

        assertEquals(project.scriptContent, store.load("recover-me").scriptContent)
        assertTrue(active.isFile)
        assertFalse(backup.exists())
    }

    @Test
    fun projectListRestoresValidBackupLeftByInterruptedReplacement() {
        val project = AndroidProjectBundle("list-recover", """{"version":1}""", emptyList())
        store.save(project)
        val active = File(root, "projects/list-recover.mobiproj")
        val backup = File(root, "projects/.list-recover.mobiproj.backup")
        assertTrue(active.renameTo(backup))

        assertEquals(listOf("list-recover"), store.list().map { it.name })
        assertTrue(active.isFile)
        assertFalse(backup.exists())
    }

    @Test
    fun deleteRemovesInterruptedProjectBackupAsWellAsActiveFile() {
        val project = AndroidProjectBundle("delete-me", """{"version":1}""", emptyList())
        store.save(project)
        val active = File(root, "projects/delete-me.mobiproj")
        val backup = File(root, "projects/.delete-me.mobiproj.backup")
        assertTrue(active.renameTo(backup))

        assertTrue(store.delete("delete-me"))
        assertFalse(backup.exists())
        assertTrue(store.list().isEmpty())
    }

    @Test
    fun restoresValidatedBackupWhenActiveProjectIsCorruptedAndPreservesEvidence() {
        val project = AndroidProjectBundle("corrupt-recovery", """{"version":1}""", emptyList())
        store.save(project)
        val active = File(root, "projects/corrupt-recovery.mobiproj")
        val backup = File(root, "projects/.corrupt-recovery.mobiproj.backup")
        assertTrue(active.copyTo(backup).exists())
        active.writeText("{invalid-project", Charsets.UTF_8)

        val restored = store.load("corrupt-recovery")

        assertEquals(project.scriptContent, restored.scriptContent)
        assertTrue(active.isFile)
        assertTrue(File(root, "projects/.corrupt-recovery.mobiproj.corrupt").isFile)
        assertFalse(backup.exists())
    }

    @Test
    fun keepsBothProjectFilesWhenActiveAndBackupAreInvalid() {
        val active = File(root, "projects/broken.mobiproj")
        val backup = File(root, "projects/.broken.mobiproj.backup")
        active.writeText("{invalid-active", Charsets.UTF_8)
        backup.writeText("{invalid-backup", Charsets.UTF_8)

        assertThrows(IOException::class.java) { store.load("broken") }
        assertTrue(active.isFile)
        assertTrue(backup.isFile)
    }

    @Test
    fun saveRecoversValidBackupBeforeReplacingCorruptedActiveProject() {
        val original = AndroidProjectBundle("save-recovery", """{"version":1}""", emptyList())
        store.save(original)
        val active = File(root, "projects/save-recovery.mobiproj")
        val backup = File(root, "projects/.save-recovery.mobiproj.backup")
        assertTrue(active.copyTo(backup).exists())
        active.writeText("{invalid-project", Charsets.UTF_8)

        val replacement = AndroidProjectBundle("save-recovery", """{"version":2}""", emptyList())
        store.save(replacement)

        assertEquals(replacement.scriptContent, store.load("save-recovery").scriptContent)
        assertTrue(File(root, "projects/.save-recovery.mobiproj.corrupt").isFile)
        assertFalse(backup.exists())
    }

    @Test
    fun listRecoversValidBackupWhenActiveProjectIsCorrupted() {
        val project = AndroidProjectBundle("list-corrupt-recovery", """{"version":1}""", emptyList())
        store.save(project)
        val active = File(root, "projects/list-corrupt-recovery.mobiproj")
        val backup = File(root, "projects/.list-corrupt-recovery.mobiproj.backup")
        assertTrue(active.copyTo(backup).exists())
        active.writeText("not-a-zip", Charsets.UTF_8)

        val listed = store.list()

        assertEquals(listOf("list-corrupt-recovery"), listed.map { it.name })
        assertEquals(project.scriptContent, store.load("list-corrupt-recovery").scriptContent)
        assertTrue(File(root, "projects/.list-corrupt-recovery.mobiproj.corrupt").isFile)
        assertFalse(backup.exists())
    }

    @Test
    fun listHidesProjectWhenBothActiveArchiveAndBackupAreInvalid() {
        val active = File(root, "projects/broken-list.mobiproj")
        val backup = File(root, "projects/.broken-list.mobiproj.backup")
        active.writeText("invalid-active", Charsets.UTF_8)
        backup.writeText("invalid-backup", Charsets.UTF_8)

        assertTrue(store.list().isEmpty())
        assertTrue(active.isFile)
        assertTrue(backup.isFile)
    }

    @Test
    fun listIgnoresInvalidNamesAndSymlinksOutsideProjectDirectory() {
        val projectsDirectory = File(root, "projects")
        File(projectsDirectory, "bad name.mobiproj").writeText("invalid")
        val outside = File(root, "outside.mobiproj")
        FileOutputStream(outside).use { AndroidProjectArchive.write(
            it, AndroidProjectBundle("outside", """{"version":1}""", emptyList())
        ) }
        Files.createSymbolicLink(File(projectsDirectory, "external.mobiproj").toPath(), outside.toPath())
        store.save(AndroidProjectBundle("valid-project", """{"version":1}""", emptyList()))

        assertEquals(listOf("valid-project"), store.list().map { it.name })
        assertThrows(IllegalArgumentException::class.java) { store.load("external") }
    }

    @Test
    fun rejectsInternalAliasWithoutDeletingOrOverwritingOtherProject() {
        store.save(AndroidProjectBundle("original", """{"version":1}""", emptyList()))
        val original = File(root, "projects/original.mobiproj")
        val alias = File(root, "projects/alias.mobiproj")
        Files.createSymbolicLink(alias.toPath(), original.toPath())
        val before = original.readBytes().toList()

        assertThrows(IllegalArgumentException::class.java) { store.load("alias") }
        assertThrows(IllegalArgumentException::class.java) { store.delete("alias") }
        assertThrows(IllegalArgumentException::class.java) {
            store.save(AndroidProjectBundle("alias", """{"version":2}""", emptyList()))
        }
        assertEquals(before, original.readBytes().toList())
        assertTrue(Files.isSymbolicLink(alias.toPath()))
        assertEquals(listOf("original"), store.list().map { it.name })
    }

    @Test
    fun rejectsMismatchedArchiveIdentityAndDoesNotRestoreWrongBackup() {
        store.save(AndroidProjectBundle("other", """{"version":1}""", emptyList()))
        val other = File(root, "projects/other.mobiproj")
        val wrongActive = other.copyTo(File(root, "projects/requested.mobiproj"))
        val wrongBackup = other.copyTo(File(root, "projects/.missing.mobiproj.backup"))

        val before = wrongActive.readBytes().toList()
        assertThrows(IOException::class.java) { store.load("requested") }
        assertThrows(IOException::class.java) {
            store.save(AndroidProjectBundle("requested", """{"version":2}""", emptyList()))
        }
        assertEquals(before, wrongActive.readBytes().toList())
        assertThrows(IOException::class.java) { store.load("missing") }
        assertTrue(wrongActive.isFile)
        assertTrue(wrongBackup.isFile)
        assertFalse(File(root, "projects/missing.mobiproj").exists())
    }

    @Test
    fun backupAliasDoesNotRestoreAnotherProjectOrBreakListing() {
        store.save(AndroidProjectBundle("original", """{"version":1}""", emptyList()))
        val original = File(root, "projects/original.mobiproj")
        val alias = File(root, "projects/.alias.mobiproj.backup")
        Files.createSymbolicLink(alias.toPath(), original.toPath())

        assertThrows(IllegalArgumentException::class.java) { store.load("alias") }
        assertEquals(listOf("original"), store.list().map { it.name })
        assertTrue(original.isFile)
        assertTrue(Files.isSymbolicLink(alias.toPath()))
    }


    @Test
    fun anotherStoreCannotRecoverOrReplaceWhileTransactionIsHeld() {
        val second = AndroidProjectStore(File(root, "projects"))
        store.save(AndroidProjectBundle("demo", """{"initial":true}""", emptyList()))
        val locked = CountDownLatch(1)
        val release = CountDownLatch(1)
        val called = CountDownLatch(1)
        val pool = Executors.newFixedThreadPool(2)
        try {
            val owner = pool.submit {
                AndroidProjectStoreTransactions.run {
                    locked.countDown()
                    check(release.await(5, TimeUnit.SECONDS))
                }
            }
            assertTrue(locked.await(5, TimeUnit.SECONDS))
            val competing = pool.submit<StoredAndroidProject> {
                called.countDown()
                second.save(AndroidProjectBundle("demo", """{"next":true}""", emptyList()))
            }
            assertTrue(called.await(5, TimeUnit.SECONDS))
            try {
                assertThrows(TimeoutException::class.java) { competing.get(100, TimeUnit.MILLISECONDS) }
            } finally {
                release.countDown()
            }
            owner.get(5, TimeUnit.SECONDS)
            competing.get(5, TimeUnit.SECONDS)
            assertEquals("""{"next":true}""", store.load("demo").scriptContent)
            assertFalse(File(root, "projects/.demo.mobiproj.backup").exists())
        } finally {
            release.countDown()
            pool.shutdownNow()
        }
    }

    @Test
    fun concurrentStoreInstancesLeaveOneCompleteScriptAndAssetPair() {
        val second = AndroidProjectStore(File(root, "projects"))
        val pool = Executors.newFixedThreadPool(4)
        try {
            val tasks = (1..16).map { index ->
                pool.submit {
                    val writer = if (index % 2 == 0) store else second
                    writer.save(AndroidProjectBundle(
                        "parallel", """{"id":$index}""",
                        listOf(AndroidProjectAsset("icon", ".png", byteArrayOf(index.toByte()))),
                    ))
                    val opened = writer.load("parallel")
                    val id = org.json.JSONObject(opened.scriptContent).getInt("id")
                    assertEquals(id.toByte(), opened.assets.single().content.single())
                }
            }
            tasks.forEach { it.get(10, TimeUnit.SECONDS) }
            assertEquals(listOf("parallel"), store.list().map { it.name })
            assertFalse(File(root, "projects/.parallel.mobiproj.backup").exists())
        } finally {
            pool.shutdownNow()
        }
    }

    @Test
    fun quarantineAliasCannotDiscardExistingRecoveryEvidence() {
        val project = AndroidProjectBundle("alias-corrupt", """{"version":1}""", emptyList())
        store.save(project)
        val active = File(root, "projects/alias-corrupt.mobiproj")
        val backup = active.copyTo(File(root, "projects/.alias-corrupt.mobiproj.backup"))
        active.writeText("invalid-active")
        val outside = File(root, "untouched.txt").apply { writeText("external evidence") }
        val quarantine = File(root, "projects/.alias-corrupt.mobiproj.corrupt")
        Files.createSymbolicLink(quarantine.toPath(), outside.toPath())
        assertThrows(IllegalArgumentException::class.java) { store.load("alias-corrupt") }
        assertEquals("external evidence", outside.readText())
        assertTrue(Files.isSymbolicLink(quarantine.toPath()))
        assertEquals("invalid-active", active.readText())
        assertTrue(backup.isFile)
    }
    @Test
    fun exactSnapshotRejectsStaleOverwriteAndDeletionAcrossStores() {
        val directory = Files.createTempDirectory("mobibot-project-expected").toFile()
        try {
            val first = AndroidProjectStore(directory)
            val second = AndroidProjectStore(directory)
            val original = AndroidProjectBundle("demo", """{"id":1}""", emptyList())
            val newer = AndroidProjectBundle("demo", """{"id":2}""", emptyList())
            assertEquals(null, first.loadSnapshotIfPresent("demo"))
            val chosen = first.saveSnapshotExpected(original, null)
            assertEquals(chosen.sha256, second.loadSnapshot("demo").sha256)
            assertThrows(IOException::class.java) { second.saveExpected(newer, null) }
            val current = second.saveSnapshotExpected(newer, chosen.sha256)
            assertEquals(current.sha256, first.loadSnapshotIfPresent("demo")?.sha256)
            assertThrows(IOException::class.java) { first.saveExpected(original, chosen.sha256) }
            assertFalse(first.deleteExpected("demo", chosen.sha256))
            assertEquals(newer.scriptContent, current.project.scriptContent)
            assertEquals(current.sha256, first.loadSnapshot("demo").sha256)
            assertTrue(first.deleteExpected("demo", current.sha256))
            assertFalse(second.deleteExpected("demo", current.sha256))
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun backupDirectoryCannotCauseDeletionOfCurrentProject() {
        val directory = Files.createTempDirectory("mobibot-project-backup-directory").toFile()
        try {
            val store = AndroidProjectStore(directory)
            store.save(AndroidProjectBundle("demo", "{}", emptyList()))
            val active = File(directory, "demo.mobiproj")
            val before = active.readBytes().toList()
            val backup = File(directory, ".demo.mobiproj.backup")
            assertTrue(backup.mkdir())
            assertTrue(store.list().none { it.name == "demo" })
            assertFalse(store.delete("demo"))
            assertEquals(before, active.readBytes().toList())
            assertTrue(backup.isDirectory)
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test
    fun repeatedProjectCorruptionPreservesHistoricalAndCurrentEvidence() {
        val project = AndroidProjectBundle("repeat-recovery", """{"steps":[]}""", emptyList())
        store.save(project)
        val active = File(root, "projects/repeat-recovery.mobiproj")
        val backup = active.copyTo(File(root, "projects/.repeat-recovery.mobiproj.backup"))
        val quarantine = File(root, "projects/.repeat-recovery.mobiproj.corrupt")
        val previous = backup.readBytes().toList()
        active.writeText("new corrupted project")
        quarantine.writeText("older corrupted project")
        assertThrows(IOException::class.java) { store.load("repeat-recovery") }
        assertEquals("new corrupted project", active.readText())
        assertEquals("older corrupted project", quarantine.readText())
        assertEquals(previous, backup.readBytes().toList())
        assertTrue(store.list().none { it.name == "repeat-recovery" })
        assertEquals("older corrupted project", quarantine.readText())
        assertTrue(quarantine.delete())
        assertTrue(quarantine.mkdir())
        assertThrows(IOException::class.java) { store.load("repeat-recovery") }
        assertTrue(quarantine.isDirectory)
        assertEquals("new corrupted project", active.readText())
        assertEquals(previous, backup.readBytes().toList())
    }


    @Test
    fun danglingActiveAndBackupEntriesAreNeverOverwrittenOrListedAsHealthy() {
        val folder = File(root, "projects")
        val missing = File(folder, "missing-target")
        val danglingActive = File(folder, "dangling.mobiproj")
        Files.createSymbolicLink(danglingActive.toPath(), missing.toPath())
        assertThrows(IllegalArgumentException::class.java) {
            store.save(AndroidProjectBundle("dangling", "{}", emptyList()))
        }
        assertThrows(IllegalArgumentException::class.java) { store.load("dangling") }
        assertThrows(IllegalArgumentException::class.java) { store.delete("dangling") }
        assertTrue(Files.isSymbolicLink(danglingActive.toPath()))

        store.save(AndroidProjectBundle("demo", "{}", emptyList()))
        val active = File(folder, "demo.mobiproj")
        val preserved = active.readBytes().toList()
        val danglingBackup = File(folder, ".demo.mobiproj.backup")
        Files.createSymbolicLink(danglingBackup.toPath(), missing.toPath())
        assertThrows(IllegalArgumentException::class.java) { store.load("demo") }
        assertThrows(IllegalArgumentException::class.java) {
            store.save(AndroidProjectBundle("demo", """{"version":2}""", emptyList()))
        }
        assertThrows(IllegalArgumentException::class.java) { store.delete("demo") }
        assertTrue(store.list().none { it.name == "demo" })
        assertTrue(Files.isSymbolicLink(danglingBackup.toPath()))
        assertEquals(preserved, active.readBytes().toList())
        assertFalse(missing.exists())
    }

    @Test
    fun refusesReplacedProjectRootBeforeBackupRecoveryReadSaveAndDelete() {
        val current = File(root, "projects")
        val originalProject = AndroidProjectBundle("demo", """{"id":1}""", emptyList())
        val original = store.saveSnapshotExpected(originalProject, null)
        val preserved = File(root, "preserved-projects")
        assertTrue(current.renameTo(preserved))
        val otherDirectory = File(root, "other-projects")
        val otherStore = AndroidProjectStore(otherDirectory)
        val other = otherStore.saveSnapshotExpected(
            AndroidProjectBundle("demo", """{"id":2}""", emptyList()), null,
        )
        val active = File(otherDirectory, "demo.mobiproj")
        val backup = File(otherDirectory, ".demo.mobiproj.backup")
        assertTrue(active.renameTo(backup))
        val before = backup.readBytes().toList()
        Files.createSymbolicLink(current.toPath(), otherDirectory.toPath())

        assertThrows(IOException::class.java) { store.list() }
        assertThrows(IOException::class.java) { store.load("demo") }
        assertThrows(IOException::class.java) { store.loadSnapshotIfPresent("missing") }
        assertThrows(IOException::class.java) { store.save(originalProject) }
        assertThrows(IOException::class.java) { store.saveSnapshotExpected(originalProject, other.sha256) }
        assertThrows(IOException::class.java) { store.delete("demo") }
        assertThrows(IOException::class.java) { store.deleteExpected("demo", other.sha256) }
        assertFalse(active.exists())
        assertEquals(before, backup.readBytes().toList())
        assertEquals(original.sha256, AndroidProjectStore(preserved).loadSnapshot("demo").sha256)
        assertTrue(Files.isSymbolicLink(current.toPath()))
    }

    @Test
    fun missingOrNonDirectoryProjectRootIsNotAnEmptyLibrary() {
        val current = File(root, "projects")
        assertTrue(store.list().isEmpty())
        assertTrue(current.delete())
        assertThrows(IOException::class.java) { store.list() }
        assertThrows(IOException::class.java) { store.loadSnapshotIfPresent("demo") }
        assertThrows(IOException::class.java) { store.delete("demo") }
        assertFalse(current.exists())
        current.writeText("preserve")
        assertThrows(IOException::class.java) { store.list() }
        assertThrows(IOException::class.java) {
            store.saveExpected(AndroidProjectBundle("demo", "{}", emptyList()), null)
        }
        assertEquals("preserve", current.readText())
    }
}
