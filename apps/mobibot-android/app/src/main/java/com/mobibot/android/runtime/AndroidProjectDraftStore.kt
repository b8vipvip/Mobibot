package com.mobibot.android.runtime

import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.security.MessageDigest

data class AndroidProjectDraftSnapshot(val project: AndroidProjectBundle, val sha256: String)

/** 将编辑器草稿安全暂存到应用私有目录，供 Activity 重建后恢复。 */
class AndroidProjectDraftStore(private val directory: File) {
    companion object {
        private const val MAX_DRAFT_BYTES = AndroidProjectArchive.MAX_TOTAL_BYTES + 1_048_576
        private val processLock = Any()
    }

    init {
        requireCanonicalManagedDirectory(directory, "项目草稿目录")
        if (!directory.exists() && !directory.mkdirs() && !directory.isDirectory) {
            throw IOException("无法创建项目草稿目录")
        }
        requireDraftDirectory()
    }

    private fun requireDraftDirectory() {
        requireCanonicalManagedDirectory(directory, "项目草稿目录")
        if (!directory.isDirectory) {
            throw IOException("项目草稿存储路径不是目录")
        }
    }

    fun save(project: AndroidProjectBundle): String = synchronized(processLock) { saveLocked(project) }

    /**
     * Replace only an owned draft. Null means no existing draft may be present.
     * A preserved orphan or another Activity's replacement is never overwritten.
     */
    fun saveExpected(project: AndroidProjectBundle, expectedSha256: String?): String =
        synchronized(processLock) {
            val current = loadLocked()
            val currentSha256 = current?.sha256
            if (currentSha256 != expectedSha256 ||
                (current != null && draftDigest(draftFile()) != currentSha256)
            ) {
                throw IOException("草稿身份已变化，拒绝覆盖其他编辑草稿")
            }
            saveLocked(project)
        }

    private fun saveLocked(project: AndroidProjectBundle): String {
        val target = draftFile()
        val backup = directDraftFile(".active-draft.backup")
        // Validate and recover any previous interrupted write before replacing it.
        if (target.exists() || backup.exists()) loadLocked()
        val temporary = File.createTempFile(".mobibot-draft-", ".tmp", directory)
        try {
            FileOutputStream(temporary).use { output ->
                AndroidProjectArchive.write(output, project)
                output.fd.sync()
            }
            val digest = draftDigest(temporary)
            if (!target.exists() && backup.exists() && !backup.renameTo(target)) {
                throw IOException("无法恢复上一次项目草稿")
            }
            if (target.exists()) {
                if (backup.exists() && !backup.delete()) {
                    throw IOException("无法清理旧草稿备份")
                }
                if (!target.renameTo(backup)) {
                    throw IOException("无法备份上一次项目草稿")
                }
            }
            if (!temporary.renameTo(target)) {
                val restored = !backup.exists() || backup.renameTo(target)
                throw IOException(if (restored) "暂存项目草稿失败" else "暂存失败，旧草稿备份保留")
            }
            // A failed cleanup leaves a recovery record; never erase it in finally.
            if (backup.exists()) backup.delete()
            return digest
        } finally {
            temporary.delete()
        }
    }

    fun load(): AndroidProjectBundle? = synchronized(processLock) { loadLocked()?.project }

    fun loadSnapshot(expectedSha256: String? = null): AndroidProjectDraftSnapshot? =
        synchronized(processLock) {
            val snapshot = loadLocked() ?: return@synchronized null
            if (draftDigest(draftFile()) != snapshot.sha256 ||
                (expectedSha256 != null && snapshot.sha256 != expectedSha256)
            ) {
                throw IOException("编辑草稿身份已变化，拒绝应用过期界面状态")
            }
            AndroidProjectDraftSnapshot(snapshot.project, snapshot.sha256)
        }

    private fun loadLocked(): AndroidProjectArchiveSnapshot? {
        val file = draftFile()
        val backup = directDraftFile(".active-draft.backup")
        if ((file.exists() && !file.isFile) || (backup.exists() && !backup.isFile)) {
            throw IOException("项目草稿路径不是普通文件，已保留原记录")
        }
        if (!file.isFile && backup.isFile) {
            val restored = readDraft(backup)
            if (!backup.renameTo(file)) throw IOException("无法恢复项目草稿备份")
            return restored
        }
        if (!file.isFile) return null
        val active = try {
            readDraft(file)
        } catch (activeError: IOException) {
            if (!backup.isFile) throw activeError
            val restored = try {
                readDraft(backup)
            } catch (backupError: IOException) {
                activeError.addSuppressed(backupError)
                throw activeError
            }
            val corrupt = directDraftFile(".active-draft.corrupt")
            // Historical quarantine evidence is never overwritten by a second recovery.
            if (corrupt.exists() || directory.list()?.contains(corrupt.name) != false) {
                throw IOException("已有隔离草稿证据或无法核实隔离路径，已保留全部记录", activeError)
            }
            if (!file.renameTo(corrupt)) throw IOException("无法隔离损坏的项目草稿", activeError)
            if (!backup.renameTo(file)) {
                corrupt.renameTo(file)
                throw IOException("无法恢复有效项目草稿备份", activeError)
            }
            return restored
        }
        if (backup.exists()) backup.delete()
        return active
    }

    private fun readDraft(file: File): AndroidProjectArchiveSnapshot {
        if (file.length() <= 0L || file.length() > MAX_DRAFT_BYTES) {
            throw IOException("项目草稿为空或超过大小限制")
        }
        return try {
            FileInputStream(file).use { AndroidProjectArchive.readSnapshot(it) }
        } catch (error: IllegalArgumentException) {
            throw IOException("项目草稿包校验失败", error)
        }
    }

    /** Explicit discard, used only for the current exact snapshot by Activity. */
    fun clearExpected(sha256: String): Boolean = synchronized(processLock) {
        require(sha256.matches(Regex("^[0-9a-f]{64}$"))) { "草稿摘要无效" }
        val active = draftFile()
        val backup = directDraftFile(".active-draft.backup")
        val current = when {
            active.isFile -> active
            backup.isFile -> backup
            else -> return@synchronized false
        }
        if (draftDigest(current) != sha256) return@synchronized false
        clearLocked()
    }

    fun clear(): Boolean = synchronized(processLock) { clearLocked() }

    private fun clearLocked(): Boolean {
        val file = draftFile()
        val backup = directDraftFile(".active-draft.backup")
        if ((file.exists() && !file.isFile) || (backup.exists() && !backup.isFile)) {
            return false
        }
        // Removal must never leave only an older backup that can resurrect later.
        if (backup.exists() && !backup.delete()) return false
        return !file.exists() || file.delete()
    }

    private fun draftDigest(file: File): String {
        if (file.length() !in 1..MAX_DRAFT_BYTES.toLong()) {
            throw IOException("项目草稿为空或超过大小限制")
        }
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buffer = ByteArray(8192)
            var total = 0L
            while (true) {
                val size = input.read(buffer)
                if (size < 0) break
                if (size == 0) continue
                total += size
                if (total > MAX_DRAFT_BYTES) throw IOException("项目草稿超过大小限制")
                digest.update(buffer, 0, size)
            }
            if (total <= 0L) throw IOException("项目草稿为空")
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun draftFile(): File = directDraftFile("active.mobiproj")

    private fun directDraftFile(fileName: String): File {
        // Do not silently follow a substituted storage root after Activity creation.
        requireDraftDirectory()
        val expected = File(directory.absoluteFile, fileName)
        if (expected.canonicalFile != expected || hasUnreadableManagedEntry(expected)) {
            throw IOException("无效的项目草稿路径或别名：$fileName")
        }
        return expected
    }
}
