package com.mobibot.android.runtime

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidDocumentImportGuardTest {
    @Test
    fun missingOrStaleSelectionCannotAuthorizeImportOrOverwrite() {
        assertEquals("editor-a", AndroidDocumentImportGuard.requireCurrent("editor-a", "editor-a"))
        assertThrows(IllegalArgumentException::class.java) {
            AndroidDocumentImportGuard.requireCurrent(null, "editor-a")
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidDocumentImportGuard.requireCurrent("editor-a", "editor-b")
        }
    }

    @Test
    fun allImagesMustValidateAndFailureNamesExactResource() {
        val assets = listOf(
            AndroidProjectAsset("first", ".png", byteArrayOf(1)),
            AndroidProjectAsset("broken", ".jpg", byteArrayOf(2)),
            AndroidProjectAsset("last", ".webp", byteArrayOf(3)),
        )
        val checked = mutableListOf<String>()
        val failure = assertThrows(IllegalArgumentException::class.java) {
            AndroidDocumentImportGuard.validateImages(assets) {
                checked += it.name
                if (it.name == "broken") throw IllegalArgumentException("decode failed")
            }
        }
        assertEquals(listOf("first", "broken"), checked)
        assertTrue(failure.message.orEmpty().contains("broken.jpg"))
        checked.clear()
        AndroidDocumentImportGuard.validateImages(assets) { checked += it.name }
        assertEquals(listOf("first", "broken", "last"), checked)
    }
}
