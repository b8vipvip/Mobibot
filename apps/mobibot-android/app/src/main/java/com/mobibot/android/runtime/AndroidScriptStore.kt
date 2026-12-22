package com.mobibot.android.runtime

import java.io.File
import java.io.FileOutputStream
import java.io.IOException

data class StoredAndroidScript(
    val name: String,
    val fileName: String,
    val modifiedAtMillis: Long,
)

class AndroidScriptStore(private val directory: File) {
    companion object {
        const val MAX_SCRIPT_BYTES = 1_048_576
        private val VALID_NAME = Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$")
    }

    init {
        if (!directory.exists() && !directory.mkdirs()) {
            throw IOException("无法创建脚本目录")
        }
        if (!directory.isDirectory) {
            throw IOException("脚本存储路径不是目录")
        }
    }

    fun save(name: String, content: String): StoredAndroidScript {
        val safeName = validateName(name)
        val bytes = content.toByteArray(Charsets.UTF_8)
        require(bytes.isNotEmpty()) { "脚本内容不能为空" }
        require(bytes.size <= MAX_SCRIPT_BYTES) { "脚本超过 1 MiB 限制" }

        val target = scriptFile(safeName)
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

    fun load(name: String): String {
        val file = scriptFile(validateName(name))
        if (!file.isFile) throw IOException("脚本不存在")
        val length = file.length()
        if (length <= 0L || length > MAX_SCRIPT_BYTES) {
            throw IOException("脚本文件为空或超过 1 MiB 限制")
        }
        return file.readText(Charsets.UTF_8)
    }

    fun delete(name: String): Boolean {
        val file = scriptFile(validateName(name))
        return !file.exists() || file.delete()
    }

    fun list(): List<StoredAndroidScript> {
        return directory.listFiles()
            .orEmpty()
            .filter { it.isFile && it.name.endsWith(".json") && it.length() in 1..MAX_SCRIPT_BYTES.toLong() }
            .map { file ->
                StoredAndroidScript(file.name.removeSuffix(".json"), file.name, file.lastModified())
            }
            .sortedByDescending { it.modifiedAtMillis }
    }

    private fun validateName(name: String): String {
        val normalized = name.trim()
        require(VALID_NAME.matches(normalized)) {
            "脚本名称只能包含中文、英文、数字、下划线或连字符，长度 1～40 个字符"
        }
        return normalized
    }

    private fun scriptFile(name: String): File {
        val file = File(directory, "$name.json").canonicalFile
        require(file.parentFile == directory.canonicalFile) { "无效的脚本路径" }
        return file
    }
}
