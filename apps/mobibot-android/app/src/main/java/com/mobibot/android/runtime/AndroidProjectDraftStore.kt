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
        val temporary = File.createTempFile(".mobibot-draft-", ".tmp", directory)
        val backup = File(directory, ".active-draft.backup")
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
        val backup = File(directory, ".active-draft.backup")
        val source = when {
            file.isFile -> file
            backup.isFile && backup.renameTo(file) -> file
            backup.isFile -> backup
            else -> return null
        }
        if (source.length() <= 0L || source.length() > MAX_DRAFT_BYTES) {
            throw IOException("项目草稿为空或超过大小限制")
        }
        return FileInputStream(source).use { AndroidProjectArchive.read(it) }
    }

    fun clear(): Boolean {
        val file = draftFile()
        val backup = File(directory, ".active-draft.backup")
        val targetDeleted = !file.exists() || file.delete()
        val backupDeleted = !backup.exists() || backup.delete()
        return targetDeleted && backupDeleted
    }

    private fun draftFile(): File {
        val file = File(directory, "active.mobiproj").canonicalFile
        require(file.parentFile == directory.canonicalFile) { "无效的项目草稿路径" }
        return file
    }
}
