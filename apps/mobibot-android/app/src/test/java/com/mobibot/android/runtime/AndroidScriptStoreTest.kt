package com.mobibot.android.runtime

import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class AndroidScriptStoreTest {
    private lateinit var root: File
    private lateinit var store: AndroidScriptStore

    @Before
    fun setUp() {
        root = createTempDir(prefix = "mobibot-scripts-")
        store = AndroidScriptStore(File(root, "scripts"))
    }

    @After
    fun tearDown() {
        root.deleteRecursively()
    }

    @Test
    fun rejectsSymbolicLinkAndDanglingLinkAsStorageRootBeforeCreatingFiles() {
        val target = File(root, "real-scripts")
        assertTrue(target.mkdir())
        val alias = File(root, "scripts-alias")
        Files.createSymbolicLink(alias.toPath(), target.toPath())
        assertThrows(IOException::class.java) { AndroidScriptStore(alias) }
        assertTrue(Files.isSymbolicLink(alias.toPath()))
        assertTrue(target.list().orEmpty().isEmpty())

        val dangling = File(root, "dangling-scripts")
        Files.createSymbolicLink(dangling.toPath(), File(root, "not-created").toPath())
        assertThrows(IOException::class.java) { AndroidScriptStore(dangling) }
        assertTrue(Files.isSymbolicLink(dangling.toPath()))
        assertFalse(File(root, "not-created").exists())
    }

    @Test
    fun savesListsLoadsAndDeletesScript() {
        val source = """{"version":1,"name":"登录流程","steps":[]}"""
        val saved = store.save("登录流程", source)

        assertEquals("登录流程.json", saved.fileName)
        assertEquals(source, store.load("登录流程"))
        assertEquals(listOf("登录流程"), store.list().map { it.name })
        assertTrue(store.delete("登录流程"))
        assertTrue(store.list().isEmpty())
        assertFalse(File(root, "scripts/登录流程.json").exists())
    }

    @Test
    fun rejectsUnsafeNamesAndEmptyContent() {
        listOf("../escape", "a/b", ".", "name.json", "has space", "").forEach { name ->
            try {
                store.save(name, "{}")
                throw AssertionError("Expected invalid name to be rejected: $name")
            } catch (_: IllegalArgumentException) {
                // Expected validation failure.
            }
        }
        try {
            store.save("empty", "")
            throw AssertionError("Expected empty content to be rejected")
        } catch (_: IllegalArgumentException) {
            // Expected validation failure.
        }
        assertTrue(store.list().isEmpty())
    }

    @Test
    fun rejectsOversizedScript() {
        val source = "x".repeat(AndroidScriptStore.MAX_SCRIPT_BYTES + 1)
        try {
            store.save("too-large", source)
            throw AssertionError("Expected oversized content to be rejected")
        } catch (_: IllegalArgumentException) {
            // Expected validation failure.
        }
        assertTrue(store.list().isEmpty())
    }

    @Test
    fun overwritesExistingScriptAndKeepsSingleEntry() {
        store.save("demo", """{"version":1,"steps":[]}""")
        val updated = """{"version":1,"name":"updated","steps":[{"action":"wait"}]}"""
        store.save("demo", updated)

        assertEquals(updated, store.load("demo"))
        assertEquals(1, store.list().size)
    }
    @Test
    fun listIgnoresInvalidNamesAndSymlinksOutsideScriptDirectory() {
        val scriptsDirectory = File(root, "scripts")
        File(scriptsDirectory, "bad name.json").writeText("""{"steps":[]}""")
        File(scriptsDirectory, ".hidden.json").writeText("""{"steps":[]}""")
        val outside = File(root, "outside.json")
        outside.writeText("""{"steps":[{"action":"external"}]}""")
        Files.createSymbolicLink(File(scriptsDirectory, "external.json").toPath(), outside.toPath())
        store.save("valid_script", """{"steps":[]}""")

        assertEquals(listOf("valid_script"), store.list().map { it.name })
        assertThrows(IllegalArgumentException::class.java) { store.load("external") }
    }

    @Test
    fun rejectsMalformedUtf8InsteadOfSilentlyReplacingScriptBytes() {
        File(root, "scripts/bad-utf8.json").writeBytes(byteArrayOf(0xC3.toByte(), 0x28))

        assertThrows(IOException::class.java) { store.load("bad-utf8") }
    }
    @Test
    fun refusesInternalAliasWithoutChangingTheOtherScript() {
        store.save("original", """{"steps":[]}""")
        val original = File(root, "scripts/original.json")
        val alias = File(root, "scripts/alias.json")
        Files.createSymbolicLink(alias.toPath(), original.toPath())
        val before = original.readBytes().toList()
        assertThrows(IllegalArgumentException::class.java) { store.load("alias") }
        assertThrows(IllegalArgumentException::class.java) { store.delete("alias") }
        assertThrows(IllegalArgumentException::class.java) { store.save("alias", "{}") }
        assertEquals(before, original.readBytes().toList())
        assertTrue(Files.isSymbolicLink(alias.toPath()))
    }

    @Test
    fun invalidUnicodeDoesNotReplacePreviouslySavedScript() {
        store.save("demo", "{}")
        assertThrows(IllegalArgumentException::class.java) { store.save("demo", "\uD800") }
        assertEquals("{}", store.load("demo"))
    }
    @Test
    fun staleConfirmationCannotDeleteReplacementAcrossStoreInstances() {
        val other = AndroidScriptStore(File(root, "scripts"))
        store.save("demo", """{"steps":[]}""")
        val selected = store.loadSnapshot("demo")
        other.save("demo", """{"steps":[{"action":"wait"}]}""")
        assertFalse(store.deleteExpected(selected.script.name, selected.sha256))
        val current = other.loadSnapshot("demo")
        assertFalse(selected.sha256 == current.sha256)
        assertEquals("""{"steps":[{"action":"wait"}]}""", current.content)
        assertTrue(store.deleteExpected(current.script.name, current.sha256))
        assertFalse(other.deleteExpected(current.script.name, current.sha256))
    }

    @Test
    fun parallelSavesAndSnapshotReadsAreWholeAndIdentityBound() {
        val directory = File(root, "scripts")
        val workers = Executors.newFixedThreadPool(4)
        val start = CountDownLatch(1)
        try {
            val jobs = (1..16).map { number ->
                workers.submit {
                    start.await()
                    val other = AndroidScriptStore(directory)
                    other.save("shared", """{"name":"$number","steps":[]}""")
                    val snapshot = other.loadSnapshot("shared")
                    assertTrue(Regex("""\{"name":"(?:[1-9]|1[0-6])","steps":\[\]\}""").matches(snapshot.content))
                    val expected = java.security.MessageDigest.getInstance("SHA-256")
                        .digest(snapshot.content.toByteArray(Charsets.UTF_8))
                        .joinToString("") { "%02x".format(it) }
                    assertEquals(expected, snapshot.sha256)
                    assertEquals("shared", snapshot.script.name)
                }
            }
            start.countDown()
            jobs.forEach { it.get(10, TimeUnit.SECONDS) }
            assertEquals(listOf("shared"), store.list().map { it.name })
        } finally {
            workers.shutdownNow()
        }
    }
    @Test
    fun staleEditorSaveAndImplicitOverwriteCannotReplaceAnotherScript() {
        val other = AndroidScriptStore(File(root, "scripts"))
        assertEquals(null, store.loadSnapshotIfPresent("demo"))
        val first = store.saveSnapshotExpected("demo", """{"id":1}""", null)
        assertEquals(first.sha256, other.loadSnapshotIfPresent("demo")?.sha256)
        assertThrows(IOException::class.java) { other.saveSnapshotExpected("demo", """{"id":2}""", null) }
        val second = other.saveSnapshotExpected("demo", """{"id":2}""", first.sha256)
        assertThrows(IOException::class.java) { store.saveSnapshotExpected("demo", """{"id":3}""", first.sha256) }
        assertEquals(second.sha256, store.loadSnapshot("demo").sha256)
        assertEquals("""{"id":2}""", store.load("demo"))
    }

    @Test
    fun aDirectoryAtTheScriptPathIsNotReplacedOrRemoved() {
        val target = File(root, "scripts/demo.json")
        assertTrue(target.mkdir())
        assertThrows(IOException::class.java) { store.saveSnapshotExpected("demo", "{}", null) }
        assertThrows(IOException::class.java) { store.save("demo", "{}") }
        assertFalse(store.delete("demo"))
        assertTrue(target.isDirectory)
    }


    @Test
    fun danglingScriptAliasCannotBeTreatedAsNewScriptSlot() {
        val missing = File(root, "scripts/missing-target")
        val alias = File(root, "scripts/dangling.json")
        Files.createSymbolicLink(alias.toPath(), missing.toPath())
        assertThrows(IllegalArgumentException::class.java) { store.save("dangling", "{}") }
        assertThrows(IllegalArgumentException::class.java) {
            store.saveSnapshotExpected("dangling", "{}", null)
        }
        assertThrows(IllegalArgumentException::class.java) { store.delete("dangling") }
        assertThrows(IllegalArgumentException::class.java) { store.loadSnapshotIfPresent("dangling") }
        assertTrue(Files.isSymbolicLink(alias.toPath()))
        assertFalse(missing.exists())
        assertTrue(store.list().isEmpty())
    }

    @Test
    fun refusesReplacedScriptRootForListReadSaveAndDelete() {
        val current = File(root, "scripts")
        val original = store.saveSnapshotExpected("demo", """{"id":1}""", null)
        val preserved = File(root, "preserved-scripts")
        assertTrue(current.renameTo(preserved))
        val otherDirectory = File(root, "other-scripts")
        val otherStore = AndroidScriptStore(otherDirectory)
        val other = otherStore.saveSnapshotExpected("demo", """{"id":2}""", null)
        val otherFile = File(otherDirectory, "demo.json")
        val before = otherFile.readBytes().toList()
        Files.createSymbolicLink(current.toPath(), otherDirectory.toPath())

        assertThrows(IOException::class.java) { store.list() }
        assertThrows(IOException::class.java) { store.load("demo") }
        assertThrows(IOException::class.java) { store.loadSnapshotIfPresent("missing") }
        assertThrows(IOException::class.java) { store.save("demo", "{}") }
        assertThrows(IOException::class.java) { store.saveSnapshotExpected("new", "{}", null) }
        assertThrows(IOException::class.java) { store.delete("demo") }
        assertThrows(IOException::class.java) { store.deleteExpected("demo", other.sha256) }
        assertEquals(before, otherFile.readBytes().toList())
        assertEquals(original.sha256, AndroidScriptStore(preserved).loadSnapshot("demo").sha256)
        assertFalse(File(otherDirectory, "new.json").exists())
        assertTrue(Files.isSymbolicLink(current.toPath()))
    }

    @Test
    fun missingOrNonDirectoryScriptRootIsNotAnEmptyLibrary() {
        val current = File(root, "scripts")
        assertTrue(store.list().isEmpty())
        assertTrue(current.delete())
        assertThrows(IOException::class.java) { store.list() }
        assertThrows(IOException::class.java) { store.loadSnapshotIfPresent("demo") }
        assertThrows(IOException::class.java) { store.delete("demo") }
        assertFalse(current.exists())
        current.writeText("preserve")
        assertThrows(IOException::class.java) { store.list() }
        assertThrows(IOException::class.java) { store.saveSnapshotExpected("demo", "{}", null) }
        assertEquals("preserve", current.readText())
    }
}
