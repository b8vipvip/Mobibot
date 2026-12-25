package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AndroidStoredEditorIdentityTest {
    private val draft = "a".repeat(64)
    private val original = "b".repeat(64)

    @Test
    fun originalFileTokenSurvivesOnlyExactDraftReconstruction() {
        assertEquals("原项目" to original,
            AndroidStoredEditorIdentity.forExactDraft(draft, draft, "原项目", original))
        assertNull(AndroidStoredEditorIdentity.forExactDraft(draft, "c".repeat(64), "原项目", original))
        assertNull(AndroidStoredEditorIdentity.forExactDraft(null, draft, "原项目", original))
        assertNull(AndroidStoredEditorIdentity.forExactDraft(draft, draft, null, original))
    }

    @Test
    fun malformedOrUnboundIdentityNeverBecomesOverwriteAuthorization() {
        assertNull(AndroidStoredEditorIdentity.forExactDraft(draft, draft, "../other", original))
        assertNull(AndroidStoredEditorIdentity.forExactDraft(draft, draft, "demo", "B".repeat(64)))
        assertNull(AndroidStoredEditorIdentity.forExactDraft("invalid", "invalid", "demo", original))
        assertNull(AndroidStoredEditorIdentity.forExactDraft(draft, draft, "demo", null))
    }
}
