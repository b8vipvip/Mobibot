package com.mobibot.android.runtime

/** Restores an editor's original storage identity only with the exact recovered draft. */
internal object AndroidStoredEditorIdentity {
    private val NAME = Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$")
    private val SHA256 = Regex("^[0-9a-f]{64}$")

    fun forExactDraft(
        expectedDraft: String?,
        actualDraft: String?,
        storedName: String?,
        storedSha256: String?,
    ): Pair<String, String>? {
        if (expectedDraft == null || expectedDraft != actualDraft || !SHA256.matches(expectedDraft)) return null
        if (storedName == null || storedSha256 == null ||
            !NAME.matches(storedName) || !SHA256.matches(storedSha256)
        ) return null
        return storedName to storedSha256
    }
}
