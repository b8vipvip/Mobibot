package com.mobibot.android.runtime

import java.io.File
import java.io.IOException
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidEditorStartupTest {
    @Test
    fun opensAllEditorStoresWhenPrivateRootIsAvailable() {
        val root = Files.createTempDirectory("mobibot-editor-open").toFile()
        try {
            val stores = AndroidEditorStores.open(root)
            assertEquals(setOf("scripts", "projects", "drafts"), root.list()!!.toSet())
            assertTrue(stores.scripts.list().isEmpty())
            assertTrue(stores.projects.list().isEmpty())
            assertEquals(null, stores.drafts.loadSnapshot())
        } finally {
            root.deleteRecursively()
        }
    }

    @Test
    fun failedStartupDoesNotTouchExistingDraftOrAliasTargetAndCanRetry() {
        val root = Files.createTempDirectory("mobibot-editor-retry").toFile()
        try {
            val opened = AndroidEditorStores.open(root)
            val script = opened.scripts.saveSnapshotExpected("demo", "{}", null)
            val project = AndroidProjectBundle("demo", """{"id":1}""", emptyList())
            val draftSha = opened.drafts.saveExpected(project, null)
            val projectSha = opened.projects.saveSnapshotExpected(project, null).sha256
            val projects = File(root, "projects")
            val preserved = File(root, "preserved-projects")
            assertTrue(projects.renameTo(preserved))
            val unrelated = File(root, "unrelated")
            assertTrue(unrelated.mkdir())
            val evidence = File(unrelated, "keep.txt")
            evidence.writeText("preserve")
            Files.createSymbolicLink(projects.toPath(), unrelated.toPath())

            assertThrows(IOException::class.java) { AndroidEditorStores.open(root) }
            assertEquals("preserve", evidence.readText())
            assertEquals(setOf("keep.txt"), unrelated.list()!!.toSet())
            assertEquals(script.sha256, opened.scripts.loadSnapshot("demo").sha256)
            assertEquals(draftSha, opened.drafts.loadSnapshot()?.sha256)
            assertTrue(Files.isSymbolicLink(projects.toPath()))
            Files.delete(projects.toPath())
            assertTrue(preserved.renameTo(projects))

            val retried = AndroidEditorStores.open(root)
            assertEquals(projectSha, retried.projects.loadSnapshot("demo").sha256)
            assertEquals(draftSha, retried.drafts.loadSnapshot(draftSha)?.sha256)
            assertEquals(script.sha256, retried.scripts.loadSnapshot("demo").sha256)
        } finally {
            root.deleteRecursively()
        }
    }

    @Test
    fun rejectsMissingOrAliasedPrivateRootWithoutCreatingChildren() {
        val parent = Files.createTempDirectory("mobibot-editor-root").toFile()
        try {
            val missing = File(parent, "missing")
            assertThrows(IOException::class.java) { AndroidEditorStores.open(missing) }
            assertFalse(missing.exists())
            val target = File(parent, "target")
            assertTrue(target.mkdir())
            val alias = File(parent, "alias")
            Files.createSymbolicLink(alias.toPath(), target.toPath())
            assertThrows(IOException::class.java) { AndroidEditorStores.open(alias) }
            assertTrue(target.list()!!.isEmpty())
            assertTrue(Files.isSymbolicLink(alias.toPath()))
        } finally {
            parent.deleteRecursively()
        }
    }

    @Test
    fun blockedStartupRetainsExactDraftAndIdentityAcrossRepeatedRetryButNoImportScope() {
        with(AndroidEditorDraftStateKeys) {
            val originalText = mapOf(
                STATE_DRAFT_SHA256 to "a".repeat(64),
                STATE_DRAFT_NAME_OVERRIDE to "原名称",
                STATE_DRAFT_SCRIPT_OVERRIDE to " ",
                STATE_DRAFT_STORED_PROJECT_NAME to "project",
                STATE_DRAFT_STORED_PROJECT_SHA to "b".repeat(64),
                STATE_DRAFT_STORED_SCRIPT_NAME to "script",
                STATE_DRAFT_STORED_SCRIPT_SHA to "c".repeat(64),
                STATE_ASSET_EDITOR_EPOCH to "prior-epoch",
                STATE_ASSET_IMPORT_SCOPE to "stale-asset",
                STATE_DOCUMENT_SCRIPT_IMPORT_SCOPE to "stale-script",
                STATE_DOCUMENT_PROJECT_IMPORT_SCOPE to "stale-project",
                "new_external_result" to "unrelated",
            )
            val originalFlags = mapOf(
                STATE_HAS_EDITOR_DRAFT to true,
                STATE_DRAFT_IS_PROJECT to true,
                STATE_DRAFT_IS_DIRTY to true,
            )
            val keptText = mutableMapOf<String, String?>()
            val keptFlags = mutableMapOf<String, Boolean>()
            copyForBlockedStartup(
                { originalText[it] }, { originalFlags[it] == true },
                { key, value -> keptText[key] = value },
                { key, value -> keptFlags[key] = value },
            )
            assertEquals(
                originalText.filterKeys {
                    it in setOf(
                        STATE_DRAFT_SHA256, STATE_DRAFT_NAME_OVERRIDE,
                        STATE_DRAFT_SCRIPT_OVERRIDE, STATE_DRAFT_STORED_PROJECT_NAME,
                        STATE_DRAFT_STORED_PROJECT_SHA, STATE_DRAFT_STORED_SCRIPT_NAME,
                        STATE_DRAFT_STORED_SCRIPT_SHA,
                    )
                },
                keptText,
            )
            assertEquals(originalFlags, keptFlags)

            val retriedText = mutableMapOf<String, String?>()
            val retriedFlags = mutableMapOf<String, Boolean>()
            copyForBlockedStartup(
                { keptText[it] }, { keptFlags[it] == true },
                { key, value -> retriedText[key] = value },
                { key, value -> retriedFlags[key] = value },
            )
            assertEquals(keptText, retriedText)
            assertEquals(keptFlags, retriedFlags)
        }
    }

    @Test
    fun blockedStartupNeverCreatesOwnershipFromMissingInvalidOrUnclaimedDigest() {
        with(AndroidEditorDraftStateKeys) {
            for ((claimed, digest) in listOf(
                false to "a".repeat(64),
                true to null,
                true to "a",
                true to "A".repeat(64),
            )) {
                copyForBlockedStartup(
                    { if (it == STATE_DRAFT_SHA256) digest else null },
                    { it == STATE_HAS_EDITOR_DRAFT && claimed },
                    { _, _ -> throw AssertionError("Unexpected draft text") },
                    { _, _ -> throw AssertionError("Unexpected draft flag") },
                )
            }
        }
    }

    @Test
    fun screenConsentIsOneShotAndDoesNotCarryAcrossEditorRecreation() {
        val original = AndroidEditorScreenConsent()
        assertFalse(original.consume(10_000))
        assertTrue(original.begin(10_000))
        assertFalse(original.begin(10_001))
        val retry = AndroidEditorScreenConsent()
        assertFalse(retry.consume(10_000))
        assertTrue(original.consume(10_000))
        assertFalse(original.consume(10_000))
        assertTrue(retry.begin(10_001))
        assertTrue(retry.consume(10_001))
        assertFalse(retry.consume(10_001))
    }

    @Test
    fun stalePriorActivityResultCannotConsumeNewActivityRequest() {
        val oldActivity = AndroidEditorScreenConsent()
        assertTrue(oldActivity.begin(12_345))

        // A recreated Activity has a new request code and independent pending state.
        val newActivity = AndroidEditorScreenConsent()
        assertTrue(newActivity.begin(23_456))

        assertFalse(newActivity.consume(12_345))
        assertFalse(newActivity.consume(12_345))
        assertTrue(newActivity.consume(23_456))
        assertFalse(newActivity.consume(23_456))
    }

    @Test
    fun wrongResultCodeLeavesCurrentRequestPendingAndRequestCodesStayInRange() {
        val consent = AndroidEditorScreenConsent()
        assertTrue(consent.begin(65_535))
        assertFalse(consent.consume(65_534))
        assertTrue(consent.consume(65_535))

        repeat(128) {
            val code = AndroidEditorScreenConsentRequestCodes.next()
            assertTrue(code in 10_000..65_535)
        }
    }

    @Test
    fun screenConsentRequestCodesNeverWrapAndReuseWithinOneProcess() {
        val sequence = AndroidEditorScreenConsentRequestCodeSequence(65_534)
        assertEquals(65_534, sequence.next())
        assertEquals(65_535, sequence.next())
        assertThrows(IllegalStateException::class.java) { sequence.next() }
        assertThrows(IllegalStateException::class.java) { sequence.next() }
    }

    @Test
    fun screenConsentRequestCodeSequenceRejectsInvalidStartingPoint() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidEditorScreenConsentRequestCodeSequence(9_999)
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidEditorScreenConsentRequestCodeSequence(65_536)
        }
    }

    @Test
    fun invalidAndroidRequestCodeIsRejectedBeforePendingStateChanges() {
        val consent = AndroidEditorScreenConsent()
        assertThrows(IllegalArgumentException::class.java) { consent.begin(-1) }
        assertThrows(IllegalArgumentException::class.java) { consent.begin(65_536) }
        assertTrue(consent.begin(10_002))
        assertTrue(consent.consume(10_002))
    }
}
