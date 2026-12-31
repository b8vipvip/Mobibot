package com.mobibot.android.runtime

/**
 * Tracks the bitmap currently owned by an ImageView. The caller must detach the
 * old drawable before recycling the value returned by [replace] or [clear].
 *
 * This class is intentionally UI-toolkit agnostic so ownership transitions can
 * be verified with deterministic unit tests.
 */
internal class AndroidDisplayedPreviewFrame<T : Any> {
    private var displayed: T? = null

    fun replace(frame: T): T? {
        val previous = displayed
        displayed = frame
        return previous?.takeUnless { it === frame }
    }

    fun clear(): T? {
        val previous = displayed
        displayed = null
        return previous
    }
}
