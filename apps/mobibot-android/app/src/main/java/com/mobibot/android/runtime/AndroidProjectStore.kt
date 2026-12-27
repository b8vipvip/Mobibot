package com.mobibot.android.runtime

import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest

data class StoredAndroidProject(
    val name: String,
    val fileName: String,
    val modifiedAtMillis: Long,
    val sizeBytes: Long,
)

data class AndroidProjectSnapshot(
    val project: AndroidProjectBundle,
    val stored: StoredAndroidProject,
    val sha256: String,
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
        requireCanonicalManagedDirectory(directory, "项目存储目录")
        if (!directory.exists() && !directory.mkdirs() && !directory.isDirectory) {
            throw IOException("无法创建项目目录")
        }
        requireExistingManagedDirectory(directory, "项目存储目录")
    }

    fun save(project: AndroidProjectBundle): StoredAndroidProject =
        AndroidProjectStoreTransactions.run { saveLocked(project) }

    /** Null means a new project only; a replacement requires the exact existing archive. */
    fun saveExpected(project: AndroidProjectBundle, expectedSha256: String?): StoredAndroidProject =
        saveSnapshotExpected(project, expectedSha256).stored

    /** Return the actual committed archive identity before releasing the shared transaction. */
    fun saveSnapshotExpected(project: AndroidProjectBundle, expectedSha256: String?): AndroidProjectSnapshot =
        AndroidProjectStoreTransactions.run {
            val name = validateName(project.scriptName)
            val target = projectFile(name)
            val backup = projectBackupFile(name)
            val current = if (target.exists() || backup.exists()) snapshotLocked(name).sha256 else null
            if (current != expectedSha256) throw IOException("项目已变化，请重新确认保存")
            saveLocked(project)
            snapshotLocked(name)
        }

    private fun saveLocked(project: AndroidProjectBundle): StoredAndroidProject {
        val name = validateName(project.scriptName)
        val target = projectFile(name)
        val backup = projectBackupFile(name)
        // Validate the stored identity and recover an interrupted replacement before saving;
        // never discard a mismatched archive or the only valid backup.
        if (target.exists() || backup.exists()) load(name)
        val temporary = File.createTempFile(".mobibot-project-", ".tmp", directory)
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
                throw IOException(
                    if (restored) "保存项目失败，已恢复旧项目"
                    else "保存项目失败，旧项目备份保留在：${backup.name}",
                )
            }
            // A failed cleanup leaves a recovery record; never erase it in finally.
            if (backup.exists()) backup.delete()
            return storedProject(name, target)
        } finally {
            temporary.delete()
        }
    }

    fun import(input: InputStream): StoredAndroidProject =
        save(AndroidProjectArchive.read(input))

    fun load(name: String): AndroidProjectBundle =
        AndroidProjectStoreTransactions.run { loadLocked(name).project }

    fun loadSnapshot(name: String): AndroidProjectSnapshot =
        AndroidProjectStoreTransactions.run { snapshotLocked(name) }

    fun loadSnapshotIfPresent(name: String): AndroidProjectSnapshot? =
        AndroidProjectStoreTransactions.run {
            val safeName = validateName(name)
            if (!projectFile(safeName).exists() && !projectBackupFile(safeName).exists()) null
            else snapshotLocked(safeName)
        }

    private fun snapshotLocked(name: String): AndroidProjectSnapshot {
        val safeName = validateName(name)
        val snapshot = loadLocked(safeName)
        val file = projectFile(safeName)
        // Identity must describe the exact bytes decoded, never a second unrelated read.
        if (archiveDigest(file) != snapshot.sha256) {
            throw IOException("项目在读取期间已变化，请重新选择")
        }
        return AndroidProjectSnapshot(snapshot.project, storedProject(safeName, file), snapshot.sha256)
    }

    private fun archiveDigest(file: File): String {
        if (file.length() !in 1..MAX_ARCHIVE_BYTES.toLong()) throw IOException("项目包大小无效")
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buffer = ByteArray(8192)
            var total = 0L
            while (true) {
                val size = input.read(buffer)
                if (size < 0) break
                if (size == 0) continue
                total += size
                if (total > MAX_ARCHIVE_BYTES) throw IOException("项目包超过大小限制")
                digest.update(buffer, 0, size)
            }
            if (total == 0L) throw IOException("项目包为空")
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun loadLocked(name: String): AndroidProjectArchiveSnapshot {
        val safeName = validateName(name)
        val file = projectFile(safeName)
        val backup = projectBackupFile(safeName)
        if ((file.exists() && !file.isFile) || (backup.exists() && !backup.isFile)) {
            throw IOException("项目路径不是普通文件，原记录已保留")
        }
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
            // Never erase an older quarantine or replace a non-regular entry.
            // Listing also detects dangling aliases, for which File.exists is false.
            if (corrupt.exists() || directory.list()?.contains(corrupt.name) != false) {
                throw IOException("已有隔离项目证据或无法核实隔离路径，已保留全部记录", activeError)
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

    private fun readProject(file: File, expectedName: String): AndroidProjectArchiveSnapshot {
        if (file.length() <= 0L || file.length() > MAX_ARCHIVE_BYTES) {
            throw IOException("项目包为空或超过大小限制")
        }
        return try {
            val snapshot = FileInputStream(file).use { AndroidProjectArchive.readSnapshot(it) }
            if (snapshot.project.scriptName != expectedName) {
                throw IOException("项目包名称与存储身份不一致：$expectedName")
            }
            snapshot
        } catch (error: IllegalArgumentException) {
            throw IOException("项目包校验失败", error)
        }
    }

    fun export(name: String, output: OutputStream) {
        AndroidProjectArchive.write(output, load(name))
    }

    fun delete(name: String): Boolean =
        AndroidProjectStoreTransactions.run { deleteLocked(name) }

    fun deleteExpected(name: String, sha256: String): Boolean =
        AndroidProjectStoreTransactions.run {
            require(sha256.matches(Regex("^[0-9a-f]{64}$"))) { "项目摘要无效" }
            val safeName = validateName(name)
            if (!projectFile(safeName).exists() && !projectBackupFile(safeName).exists()) {
                return@run false
            }
            if (snapshotLocked(safeName).sha256 != sha256) return@run false
            deleteLocked(safeName)
        }

    private fun deleteLocked(name: String): Boolean {
        val safeName = validateName(name)
        val file = projectFile(safeName)
        val backup = projectBackupFile(safeName)
        if ((file.exists() && !file.isFile) || (backup.exists() && !backup.isFile)) return false
        if (backup.exists() && !backup.delete()) return false
        return !file.exists() || file.delete()
    }

    fun list(): List<StoredAndroidProject> =
        AndroidProjectStoreTransactions.run { listLocked() }

    private fun listLocked(): List<StoredAndroidProject> {
        val invalidBackupNames = mutableSetOf<String>()
        val initialDirectory = requireExistingManagedDirectory(directory, "项目存储目录")
        val initialEntries = initialDirectory.listFiles() ?: throw IOException("无法读取项目存储目录")
        initialEntries
            .filter { it.name.startsWith(".") && it.name.endsWith(".mobiproj.backup") }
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
        val canonicalDirectory = requireExistingManagedDirectory(directory, "项目存储目录")
        // Recovery can change the listing, so enumerate the checked directory again.
        val entries = canonicalDirectory.listFiles() ?: throw IOException("无法读取项目存储目录")
        return entries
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
        val root = requireExistingManagedDirectory(directory, "项目存储目录")
        val expected = File(root, fileName)
        require(expected.canonicalFile == expected && !hasUnreadableManagedEntry(expected)) {
            "无效的项目路径或别名"
        }
        return expected
    }
}
