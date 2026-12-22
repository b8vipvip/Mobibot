package com.mobibot.android.runtime

import java.io.File
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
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
}
