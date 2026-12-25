package com.mobibot.android.runtime

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidProjectDraftGuardTest {
    private val project = AndroidProjectBundle(
        scriptName = "登录流程",
        scriptContent = """{"version":1,"steps":[]}""",
        assets = emptyList(),
    )

    @Test
    fun unchangedProjectDoesNotRequireConfirmation() {
        assertFalse(
            AndroidProjectDraftGuard.hasUnsavedChanges(
                project, project.scriptName, project.scriptContent, false
            )
        )
    }

    @Test
    fun changedScriptRequiresConfirmation() {
        assertTrue(
            AndroidProjectDraftGuard.hasUnsavedChanges(
                project, project.scriptName, project.scriptContent + " ", false
            )
        )
    }

    @Test
    fun renamedProjectRequiresConfirmation() {
        assertTrue(
            AndroidProjectDraftGuard.hasUnsavedChanges(
                project, "新名称", project.scriptContent, false
            )
        )
    }

    @Test
    fun changedAssetsRequireConfirmation() {
        assertTrue(
            AndroidProjectDraftGuard.hasUnsavedChanges(
                project, project.scriptName, project.scriptContent, true
            )
        )
    }

    @Test
    fun ordinaryScriptWithoutActiveProjectDoesNotRequireConfirmation() {
        assertFalse(
            AndroidProjectDraftGuard.hasUnsavedChanges(
                null, "普通脚本", "{}", true
            )
        )
    }
    @Test
    fun standaloneEditorsPromptForChangedNameContentOrRecoveredDraft() {
        assertFalse(AndroidProjectDraftGuard.hasUnsavedStandaloneChanges("demo", "{}", "demo", "{}", false))
        assertTrue(AndroidProjectDraftGuard.hasUnsavedStandaloneChanges("demo", "{}", "new", "{}", false))
        assertTrue(AndroidProjectDraftGuard.hasUnsavedStandaloneChanges("demo", "{}", "demo", "{ }", false))
        assertTrue(AndroidProjectDraftGuard.hasUnsavedStandaloneChanges("demo", "{}", "demo", "{}", true))
        assertFalse(AndroidProjectDraftGuard.hasUnsavedStandaloneChanges("", "", "", "", true))
    }
}
