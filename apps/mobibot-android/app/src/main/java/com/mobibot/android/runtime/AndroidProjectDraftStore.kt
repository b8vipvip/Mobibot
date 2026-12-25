package com.mobibot.android.runtime

import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException

/** 将编辑器草稿安全暂存到应用私有目录，供 Activity 重建后恢复。 */
class AndroidProjectDraftStore(private val directory: File) {
    companion object {
        private const val MAX_DRAFT_BYTES = AndroidProjectArchive.MAX_TOTAL_BYTES + 1_048_576
    }

    init {
        if (!directory.exists() && !directory.mkdirs()) {
            throw IOException("无法创建项目草稿目录")
        }
        if (!directory.isDirectory) {
            throw IOException("项目草稿存储路径不是目录")
        }
    }

    fun save(project: AndroidProjectBundle) {
        val target = draftFile()
        val backup = directDraftFile(".active-draft.backup")
        // Validate and recover any previous interrupted write before replacing it.
        if (backup.exists()) load()
        val temporary = File.createTempFile(".mobibot-draft-", ".tmp", directory)
        var preserveBackup = false
        try {
            FileOutputStream(temporary).use { output ->
                AndroidProjectArchive.write(output, project)
                output.fd.sync()
            }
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
                if (!restored) preserveBackup = true
                throw IOException(if (restored) "暂存项目草稿失败" else "暂存失败，旧草稿备份保留")
            }
            if (backup.exists() && !backup.delete()) {
                preserveBackup = true
            }
        } finally {
            temporary.delete()
            if (!preserveBackup && backup.exists()) backup.delete()
        }
    }

    fun load(): AndroidProjectBundle? {
        val file = draftFile()
        val backup = directDraftFile(".active-draft.backup")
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
            if (corrupt.exists() && !corrupt.delete()) {
                throw IOException("无法保留损坏的项目草稿", activeError)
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

    private fun readDraft(file: File): AndroidProjectBundle {
        if (file.length() <= 0L || file.length() > MAX_DRAFT_BYTES) {
            throw IOException("项目草稿为空或超过大小限制")
        }
        return try {
            FileInputStream(file).use { AndroidProjectArchive.read(it) }
        } catch (error: IllegalArgumentException) {
            throw IOException("项目草稿包校验失败", error)
        }
    }

    fun clear(): Boolean {
        val file = draftFile()
        val backup = directDraftFile(".active-draft.backup")
        val targetDeleted = !file.exists() || file.delete()
        val backupDeleted = !backup.exists() || backup.delete()
        return targetDeleted && backupDeleted
    }

    private fun draftFile(): File = directDraftFile("active.mobiproj")

    private fun directDraftFile(fileName: String): File {
        val expected = File(directory.canonicalFile, fileName)
        if (expected.canonicalFile != expected) {
            throw IOException("无效的项目草稿路径或别名：$fileName")
        }
        return expected
    }
}
