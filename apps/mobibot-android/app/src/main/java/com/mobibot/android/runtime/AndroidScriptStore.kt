package com.mobibot.android.runtime

import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.nio.charset.CharacterCodingException
import java.security.MessageDigest

data class StoredAndroidScript(
    val name: String,
    val fileName: String,
    val modifiedAtMillis: Long,
)

data class AndroidScriptSnapshot(
    val script: StoredAndroidScript,
    val content: String,
    val sha256: String,
)

class AndroidScriptStore(private val directory: File) {
    companion object {
        const val MAX_SCRIPT_BYTES = 1_048_576
        private val processLock = Any()
        private val VALID_NAME = Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$")
    }

    init {
        requireCanonicalManagedDirectory(directory, "脚本存储目录")
        if (!directory.exists() && !directory.mkdirs() && !directory.isDirectory) {
            throw IOException("无法创建脚本目录")
        }
        requireExistingManagedDirectory(directory, "脚本存储目录")
    }

    fun save(name: String, content: String): StoredAndroidScript = synchronized(processLock) {
        saveLocked(name, content)
    }

    /** Null is an empty slot, never implicit authorization to overwrite an existing script. */
    fun saveSnapshotExpected(name: String, content: String, expectedSha256: String?): AndroidScriptSnapshot =
        synchronized(processLock) {
            val safeName = validateName(name)
            val target = scriptFile(safeName)
            val current = if (target.exists()) snapshotLocked(safeName).sha256 else null
            if (current != expectedSha256) throw IOException("脚本已变化，请重新确认保存")
            saveLocked(safeName, content)
            snapshotLocked(safeName)
        }

    private fun saveLocked(name: String, content: String): StoredAndroidScript {
        val safeName = validateName(name)
        val bytes = AndroidScriptTransfer.encodeUtf8(content, MAX_SCRIPT_BYTES)

        val target = scriptFile(safeName)
        if (target.exists() && !target.isFile) throw IOException("脚本路径不是普通文件")
        val temporary = File.createTempFile(".mobibot-", ".tmp", directory)
        try {
            FileOutputStream(temporary).use { output ->
                output.write(bytes)
                output.fd.sync()
            }
            if (!temporary.renameTo(target)) {
                throw IOException("保存脚本失败，请检查设备存储空间")
            }
        } finally {
            if (temporary.exists()) temporary.delete()
        }
        return StoredAndroidScript(safeName, target.name, target.lastModified())
    }

    fun load(name: String): String = synchronized(processLock) { loadLocked(name) }

    private fun loadLocked(name: String): String {
        val file = scriptFile(validateName(name))
        if (!file.isFile) throw IOException("脚本不存在")
        val length = file.length()
        if (length <= 0L || length > MAX_SCRIPT_BYTES) {
            throw IOException("脚本文件为空或超过 1 MiB 限制")
        }
        return try {
            FileInputStream(file).use { AndroidScriptTransfer.readUtf8(it, MAX_SCRIPT_BYTES) }
        } catch (error: CharacterCodingException) {
            throw IOException("脚本文件不是有效的 UTF-8 文本", error)
        } catch (error: IllegalArgumentException) {
            throw IOException("脚本文件为空或超过 1 MiB 限制", error)
        }
    }

    /** Read bytes and their identity under the same process-wide transaction. */
    fun loadSnapshot(name: String): AndroidScriptSnapshot = synchronized(processLock) {
        snapshotLocked(name)
    }

    fun loadSnapshotIfPresent(name: String): AndroidScriptSnapshot? = synchronized(processLock) {
        val safeName = validateName(name)
        if (!scriptFile(safeName).exists()) null else snapshotLocked(safeName)
    }

    private fun snapshotLocked(name: String): AndroidScriptSnapshot {
        val safeName = validateName(name)
        val file = scriptFile(safeName)
        val content = loadLocked(safeName)
        val bytes = AndroidScriptTransfer.encodeUtf8(content, MAX_SCRIPT_BYTES)
        val digest = MessageDigest.getInstance("SHA-256").digest(bytes)
            .joinToString("") { "%02x".format(it) }
        return AndroidScriptSnapshot(
            StoredAndroidScript(safeName, file.name, file.lastModified()),
            content,
            digest,
        )
    }

    /** Do not let a stale confirmation remove a replacement script. */
    fun deleteExpected(name: String, sha256: String): Boolean = synchronized(processLock) {
        require(sha256.matches(Regex("^[0-9a-f]{64}$"))) { "脚本摘要无效" }
        val file = scriptFile(validateName(name))
        if (!file.isFile || snapshotLocked(name).sha256 != sha256) return@synchronized false
        file.delete()
    }

    fun delete(name: String): Boolean = synchronized(processLock) {
        val file = scriptFile(validateName(name))
        !file.exists() || (file.isFile && file.delete())
    }

    fun list(): List<StoredAndroidScript> = synchronized(processLock) { listLocked() }

    private fun listLocked(): List<StoredAndroidScript> {
        val canonicalDirectory = requireExistingManagedDirectory(directory, "脚本存储目录")
        val entries = canonicalDirectory.listFiles() ?: throw IOException("无法读取脚本存储目录")
        return entries
            .mapNotNull { file ->
                if (!file.isFile || !file.name.endsWith(".json")) return@mapNotNull null
                val name = file.name.removeSuffix(".json")
                if (!VALID_NAME.matches(name)) return@mapNotNull null
                if (file.length() !in 1..MAX_SCRIPT_BYTES.toLong()) return@mapNotNull null

                // A symlink can make a seemingly local script name resolve outside the
                // script directory (or alias a different script). Never enumerate it.
                val expectedPath = File(canonicalDirectory, file.name)
                if (file.canonicalFile != expectedPath) return@mapNotNull null
                StoredAndroidScript(name, file.name, file.lastModified())
            }
            .sortedWith(compareByDescending<StoredAndroidScript> { it.modifiedAtMillis }.thenBy { it.name })
    }

    private fun validateName(name: String): String {
        val normalized = name.trim()
        require(VALID_NAME.matches(normalized)) {
            "脚本名称只能包含中文、英文、数字、下划线或连字符，长度 1～40 个字符"
        }
        return normalized
    }

    private fun scriptFile(name: String): File {
        val root = requireExistingManagedDirectory(directory, "脚本存储目录")
        val expected = File(root, "$name.json")
        require(expected.canonicalFile == expected && !hasUnreadableManagedEntry(expected)) {
            "无效的脚本路径或别名"
        }
        return expected
    }
}
