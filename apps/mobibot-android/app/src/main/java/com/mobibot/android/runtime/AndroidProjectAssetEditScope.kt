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
        fun bytes(value: ByteArray) {
            digest.update(ByteBuffer.allocate(4).putInt(value.size).array())
            digest.update(value)
        }
        fun text(value: String) = bytes(value.toByteArray(Charsets.UTF_8))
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
