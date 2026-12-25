package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class AndroidProjectAssetEditScopeTest {
    @Test
    fun exactAssetContentAndEditorGenerationArePartOfTheScope() {
        val original = byteArrayOf(1, 2, 3)
        val project = AndroidProjectBundle("demo", "{}", listOf(AndroidProjectAsset("icon", ".png", original)))
        fun scope(epoch: String = "editor-a", value: AndroidProjectBundle = project) =
            AndroidProjectAssetEditScope.fingerprint(value, epoch, true, "demo" to "old", null)
        val before = scope()
        assertEquals(before, scope())
        assertNotEquals(before, scope("editor-b"))
        assertNotEquals(before, scope(value = project.copy(scriptContent = "{ }")))
        original[0] = 9
        assertNotEquals(before, scope())
    }

    @Test
    fun projectAndScriptStorageIdentitiesCannotShareAConfirmation() {
        val project = AndroidProjectBundle("demo", "{}", emptyList())
        val original = AndroidProjectAssetEditScope.fingerprint(project, "editor", true, "demo" to "old", null)
        assertNotEquals(original, AndroidProjectAssetEditScope.fingerprint(project, "editor", true, "demo" to "new", null))
        assertNotEquals(original, AndroidProjectAssetEditScope.fingerprint(project, "editor", true, "demo" to "old", "demo" to "new"))
        assertNotEquals(original, AndroidProjectAssetEditScope.fingerprint(project, "editor", false, null, null))
    }

    @Test
    fun malformedUtf16EditorTextCannotShareApprovalWithLiteralReplacement() {
        val project = AndroidProjectBundle("demo", "?", emptyList())
        fun scope(text: String) = AndroidProjectAssetEditScope.fingerprint(
            project.copy(scriptContent = text), "editor", false, null, null,
        )
        val isolatedHigh = "\uD800"
        assertNotEquals(scope("?"), scope(isolatedHigh))
        assertNotEquals(scope("\uD801"), scope(isolatedHigh))
        assertNotEquals(scope("\uDC00"), scope(isolatedHigh))
        assertNotEquals(scope("😀"), scope("😁"))
        assertEquals(scope("a".repeat(4095) + "😀"), scope("a".repeat(4095) + "😀"))
        assertNotEquals(
            scope("a".repeat(4095) + "😀"), scope("a".repeat(4095) + "😁"),
        )
    }
}
