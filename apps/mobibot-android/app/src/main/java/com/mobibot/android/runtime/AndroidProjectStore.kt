package com.mobibot.android.runtime

import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream

data class StoredAndroidProject(
    val name: String,
    val fileName: String,
    val modifiedAtMillis: Long,
    val sizeBytes: Long,
)

/** 将完整项目包作为单个原子替换文件持久化，避免脚本与资源部分写入。 */
class AndroidProjectStore(private val directory: File) {
    companion object {
        private val VALID_NAME = Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$")
        private const val MAX_ARCHIVE_BYTES = AndroidProjectArchive.MAX_TOTAL_BYTES + 1_048_576
    }

    init {
        if (!directory.exists() && !directory.mkdirs()) {
            throw IOException("无法创建项目目录")
        }
        if (!directory.isDirectory) {
            throw IOException("项目存储路径不是目录")
        }
    }

    fun save(project: AndroidProjectBundle): StoredAndroidProject {
        val name = validateName(project.scriptName)
        val target = projectFile(name)
        val temporary = File.createTempFile(".mobibot-project-", ".tmp", directory)
        var backup: File? = null
        var preserveBackup = false
        try {
            FileOutputStream(temporary).use { output ->
                AndroidProjectArchive.write(output, project)
                output.fd.sync()
            }
            if (target.exists()) {
                backup = File.createTempFile(".mobibot-backup-", ".tmp", directory)
                if (!backup.delete() || !target.renameTo(backup)) {
                    throw IOException("无法安全备份旧项目")
                }
            }
            if (!temporary.renameTo(target)) {
                val restored = backup?.renameTo(target) ?: true
                if (!restored) preserveBackup = true
                throw IOException(
                    if (restored) "保存项目失败，已恢复旧项目"
                    else "保存项目失败，旧项目备份保留在：${backup?.name}",
                )
            }
            backup?.delete()
            return storedProject(name, target)
        } finally {
            temporary.delete()
            if (!preserveBackup) backup?.delete()
        }
    }

    fun import(input: InputStream): StoredAndroidProject =
        save(AndroidProjectArchive.read(input))

    fun load(name: String): AndroidProjectBundle {
        val file = projectFile(validateName(name))
        if (!file.isFile) throw IOException("项目不存在")
        if (file.length() <= 0L || file.length() > MAX_ARCHIVE_BYTES) {
            throw IOException("项目包为空或超过大小限制")
        }
        return FileInputStream(file).use { AndroidProjectArchive.read(it) }
    }

    fun export(name: String, output: OutputStream) {
        AndroidProjectArchive.write(output, load(name))
    }

    fun delete(name: String): Boolean {
        val file = projectFile(validateName(name))
        return !file.exists() || file.delete()
    }

    fun list(): List<StoredAndroidProject> =
        directory.listFiles()
            .orEmpty()
            .filter {
                it.isFile &&
                    it.name.endsWith(".mobiproj") &&
                    it.length() in 1..MAX_ARCHIVE_BYTES.toLong()
            }
            .map { file ->
                storedProject(file.name.removeSuffix(".mobiproj"), file)
            }
            .sortedByDescending { it.modifiedAtMillis }

    private fun storedProject(name: String, file: File) = StoredAndroidProject(
        name = name,
        fileName = file.name,
        modifiedAtMillis = file.lastModified(),
        sizeBytes = file.length(),
    )

    private fun validateName(name: String): String {
        require(VALID_NAME.matches(name)) {
            "项目名称只能包含中文、英文、数字、下划线或连字符，长度 1～40"
        }
        return name
    }

    private fun projectFile(name: String): File {
        val file = File(directory, "$name.mobiproj").canonicalFile
        require(file.parentFile == directory.canonicalFile) { "无效的项目路径" }
        return file
    }
}
