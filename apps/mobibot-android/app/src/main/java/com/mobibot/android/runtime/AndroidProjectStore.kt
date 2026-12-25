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

/** Single app-process transaction boundary for all Activity/store instances. */
internal object AndroidProjectStoreTransactions {
    private val lock = Any()

    fun <T> run(action: () -> T): T = synchronized(lock) { action() }
}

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

    fun save(project: AndroidProjectBundle): StoredAndroidProject =
        AndroidProjectStoreTransactions.run { saveLocked(project) }

    private fun saveLocked(project: AndroidProjectBundle): StoredAndroidProject {
        val name = validateName(project.scriptName)
        val target = projectFile(name)
        val backup = projectBackupFile(name)
        // Validate the stored identity and recover an interrupted replacement before saving;
        // never discard a mismatched archive or the only valid backup.
        if (target.exists() || backup.exists()) load(name)
        val temporary = File.createTempFile(".mobibot-project-", ".tmp", directory)
        var preserveBackup = false
        try {
            FileOutputStream(temporary).use { output ->
                AndroidProjectArchive.write(output, project)
                output.fd.sync()
            }
            if (!target.exists() && backup.exists() && !backup.renameTo(target)) {
                throw IOException("无法恢复上一次项目备份")
            }
            if (target.exists()) {
                if (backup.exists() && !backup.delete()) {
                    throw IOException("无法清理旧项目备份")
                }
                if (!target.renameTo(backup)) {
                    throw IOException("无法安全备份旧项目")
                }
            }
            if (!temporary.renameTo(target)) {
                val restored = !backup.exists() || backup.renameTo(target)
                if (!restored) preserveBackup = true
                throw IOException(
                    if (restored) "保存项目失败，已恢复旧项目"
                    else "保存项目失败，旧项目备份保留在：${backup.name}",
                )
            }
            if (backup.exists() && !backup.delete()) preserveBackup = true
            return storedProject(name, target)
        } finally {
            temporary.delete()
            if (!preserveBackup && backup.exists()) backup.delete()
        }
    }

    fun import(input: InputStream): StoredAndroidProject =
        save(AndroidProjectArchive.read(input))

    fun load(name: String): AndroidProjectBundle =
        AndroidProjectStoreTransactions.run { loadLocked(name) }

    private fun loadLocked(name: String): AndroidProjectBundle {
        val safeName = validateName(name)
        val file = projectFile(safeName)
        val backup = projectBackupFile(safeName)
        if (!file.isFile && backup.isFile) {
            val restored = readProject(backup, safeName)
            if (!backup.renameTo(file)) throw IOException("无法恢复项目备份")
            return restored
        }
        if (!file.isFile) throw IOException("项目不存在")
        val active = try {
            readProject(file, safeName)
        } catch (activeError: IOException) {
            if (!backup.isFile) throw activeError
            val restored = try {
                readProject(backup, safeName)
            } catch (backupError: IOException) {
                activeError.addSuppressed(backupError)
                throw activeError
            }
            val corrupt = directProjectFile(".$safeName.mobiproj.corrupt")
            if (corrupt.exists() && !corrupt.delete()) {
                throw IOException("无法保留损坏项目文件", activeError)
            }
            if (!file.renameTo(corrupt)) throw IOException("无法隔离损坏项目文件", activeError)
            if (!backup.renameTo(file)) {
                corrupt.renameTo(file)
                throw IOException("无法恢复有效项目备份", activeError)
            }
            return restored
        }
        if (backup.exists()) backup.delete()
        return active
    }

    private fun readProject(file: File, expectedName: String): AndroidProjectBundle {
        if (file.length() <= 0L || file.length() > MAX_ARCHIVE_BYTES) {
            throw IOException("项目包为空或超过大小限制")
        }
        return try {
            val project = FileInputStream(file).use { AndroidProjectArchive.read(it) }
            if (project.scriptName != expectedName) {
                throw IOException("项目包名称与存储身份不一致：$expectedName")
            }
            project
        } catch (error: IllegalArgumentException) {
            throw IOException("项目包校验失败", error)
        }
    }

    fun export(name: String, output: OutputStream) {
        AndroidProjectArchive.write(output, load(name))
    }

    fun delete(name: String): Boolean =
        AndroidProjectStoreTransactions.run { deleteLocked(name) }

    private fun deleteLocked(name: String): Boolean {
        val safeName = validateName(name)
        val file = projectFile(safeName)
        val backup = projectBackupFile(safeName)
        val targetDeleted = !file.exists() || file.delete()
        val backupDeleted = !backup.exists() || backup.delete()
        return targetDeleted && backupDeleted
    }

    fun list(): List<StoredAndroidProject> =
        AndroidProjectStoreTransactions.run { listLocked() }

    private fun listLocked(): List<StoredAndroidProject> {
        val invalidBackupNames = mutableSetOf<String>()
        directory.listFiles().orEmpty()
            .filter { it.isFile && it.name.startsWith(".") && it.name.endsWith(".mobiproj.backup") }
            .forEach { backup ->
                val name = backup.name.removePrefix(".").removeSuffix(".mobiproj.backup")
                if (VALID_NAME.matches(name)) {
                    try {
                        // Use the same validation and recovery path as an explicit open:
                        // a corrupt active archive must not shadow a valid backup.
                        load(name)
                    } catch (_: IllegalArgumentException) {
                        // A backup or active alias must never be followed during recovery.
                        invalidBackupNames += name
                    } catch (_: IOException) {
                        // Keep both files for diagnosis, but do not present an invalid
                        // active/backup pair as a healthy project in the project picker.
                        invalidBackupNames += name
                    }
                }
            }
        val canonicalDirectory = directory.canonicalFile
        return directory.listFiles()
            .orEmpty()
            .mapNotNull { file ->
                if (!file.isFile || !file.name.endsWith(".mobiproj")) return@mapNotNull null
                val name = file.name.removeSuffix(".mobiproj")
                if (!VALID_NAME.matches(name) || name in invalidBackupNames) return@mapNotNull null
                if (file.length() !in 1..MAX_ARCHIVE_BYTES.toLong()) return@mapNotNull null
                val canonicalFile = try {
                    file.canonicalFile
                } catch (_: IOException) {
                    return@mapNotNull null
                }
                // Do not show symlinks to external files or aliases of another
                // project file: the displayed project name must identify its own
                // direct child in the managed project directory.
                if (canonicalFile != File(canonicalDirectory, file.name)) return@mapNotNull null
                storedProject(name, file)
            }
            .sortedByDescending { it.modifiedAtMillis }
    }

    private fun projectBackupFile(name: String): File =
        directProjectFile(".$name.mobiproj.backup")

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

    private fun projectFile(name: String): File = directProjectFile("$name.mobiproj")

    private fun directProjectFile(fileName: String): File {
        val expected = File(directory.canonicalFile, fileName)
        require(expected.canonicalFile == expected) { "无效的项目路径或别名" }
        return expected
    }
}
