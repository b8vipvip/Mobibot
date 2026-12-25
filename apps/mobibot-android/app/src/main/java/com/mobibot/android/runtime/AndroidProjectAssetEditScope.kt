package com.mobibot.android.runtime

import java.nio.ByteBuffer
import java.security.MessageDigest

/** Binds a file-picker or resource confirmation to the exact current editor. */
internal object AndroidProjectAssetEditScope {
    fun fingerprint(
        project: AndroidProjectBundle,
        epoch: String,
        isProject: Boolean,
        projectIdentity: Pair<String, String>?,
        scriptIdentity: Pair<String, String>?,
    ): String {
        val digest = MessageDigest.getInstance("SHA-256")
        digest.update("mobibot-editor-scope-v2".toByteArray(Charsets.US_ASCII))
        fun bytes(value: ByteArray) {
            digest.update(ByteBuffer.allocate(4).putInt(value.size).array())
            digest.update(value)
        }
        // This is the exact editable text, not a persisted UTF-8 document.
        // CharsetEncoder replacement would conflate an isolated surrogate with
        // a literal question mark, allowing a stale file-picker confirmation.
        // Hash UTF-16 code units without normalization, in bounded blocks.
        fun text(value: String) {
            digest.update(ByteBuffer.allocate(4).putInt(value.length).array())
            val buffer = ByteBuffer.allocate(8192)
            value.forEach { unit ->
                if (buffer.remaining() < 2) {
                    digest.update(buffer.array(), 0, buffer.position())
                    buffer.clear()
                }
                buffer.putChar(unit)
            }
            digest.update(buffer.array(), 0, buffer.position())
        }
        fun identity(value: Pair<String, String>?) {
            text(if (value == null) "absent" else "present")
            if (value != null) {
                text(value.first)
                text(value.second)
            }
        }
        text(epoch)
        text(if (isProject) "project" else "script")
        identity(projectIdentity)
        identity(scriptIdentity)
        text(project.scriptName)
        text(project.scriptContent)
        digest.update(ByteBuffer.allocate(4).putInt(project.assets.size).array())
        project.assets.forEach { asset ->
            text(asset.name)
            text(asset.extension)
            bytes(asset.content)
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }
}
