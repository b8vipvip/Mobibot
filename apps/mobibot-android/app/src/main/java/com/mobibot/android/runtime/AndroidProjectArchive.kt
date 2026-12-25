package com.mobibot.android.runtime

import java.io.ByteArrayOutputStream
import java.io.FilterOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import org.json.JSONArray
import org.json.JSONObject

data class AndroidProjectAsset(
    val name: String,
    val extension: String,
    val content: ByteArray,
)

data class AndroidProjectBundle(
    val scriptName: String,
    val scriptContent: String,
    val assets: List<AndroidProjectAsset>,
)

/**
 * Mobibot 完整项目 ZIP 传输格式。
 *
 * ZIP 内只允许 manifest.json、scripts/<name>.json 和 assets/<name>.<ext>，
 * 导入时限制解压大小、条目数、路径和 SHA-256，防止路径穿越与 ZIP 炸弹。
 */
object AndroidProjectArchive {
    const val MAX_SCRIPT_BYTES = 1_048_576
    const val MAX_ASSET_BYTES = 5 * 1_048_576
    const val MAX_ASSETS = 100
    const val MAX_TOTAL_BYTES = 20 * 1_048_576
    private const val MAX_MANIFEST_BYTES = 64 * 1_024
    private const val MAX_ENTRIES = MAX_ASSETS + 2
    private val VALID_NAME = Regex("^[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}$")
    private val VALID_EXTENSIONS = setOf(".png", ".jpg", ".jpeg", ".bmp", ".webp")

    fun write(output: OutputStream, project: AndroidProjectBundle) {
        val scriptName = validateName(project.scriptName)
        val scriptBytes = AndroidScriptTransfer.encodeUtf8(project.scriptContent, MAX_SCRIPT_BYTES)
        require(project.assets.size <= MAX_ASSETS) { "项目资源不能超过 100 个" }

        val seenNames = mutableSetOf<String>()
        var totalBytes = scriptBytes.size.toLong()
        val manifestAssets = JSONArray()
        val preparedAssets = project.assets.map { asset ->
            val name = validateName(asset.name)
            val extension = validateExtension(asset.extension)
            require(seenNames.add(name)) { "项目资源名称不能重复：$name" }
            require(asset.content.isNotEmpty()) { "项目资源不能为空：$name" }
            require(asset.content.size <= MAX_ASSET_BYTES) { "项目资源超过 5 MiB：$name" }
            totalBytes += asset.content.size
            val path = "assets/$name$extension"
            val digest = sha256(asset.content)
            manifestAssets.put(
                JSONObject()
                    .put("name", name)
                    .put("extension", extension)
                    .put("path", path)
                    .put("sha256", digest)
                    .put("sizeBytes", asset.content.size),
            )
            path to asset.content
        }
        val scriptPath = "scripts/$scriptName.json"
        val manifest = JSONObject()
            .put("format", "mobibot-project")
            .put("version", 1)
            .put("scriptName", scriptName)
            .put("scriptPath", scriptPath)
            .put("scriptSizeBytes", scriptBytes.size)
            .put("scriptSha256", sha256(scriptBytes))
            .put("assets", manifestAssets)
        val manifestBytes = manifest.toString().toByteArray(Charsets.UTF_8)
        require(totalBytes + manifestBytes.size <= MAX_TOTAL_BYTES) {
            "项目解压后总大小不能超过 20 MiB"
        }

        ZipOutputStream(NonClosingOutputStream(output)).use { zip ->
            putEntry(zip, "manifest.json", manifestBytes)
            putEntry(zip, scriptPath, scriptBytes)
            preparedAssets.forEach { (path, bytes) -> putEntry(zip, path, bytes) }
            zip.finish()
        }
    }

    fun read(input: InputStream): AndroidProjectBundle {
        val entries = linkedMapOf<String, ByteArray>()
        var totalBytes = 0L
        ZipInputStream(input).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                require(!entry.isDirectory) { "项目包不能包含目录条目" }
                require(entries.size < MAX_ENTRIES) { "项目包文件数量超过限制" }
                validateEntryPath(entry.name)
                require(!entries.containsKey(entry.name)) { "项目包包含重复文件：${entry.name}" }
                val limit = when {
                    entry.name == "manifest.json" -> MAX_MANIFEST_BYTES
                    entry.name.startsWith("scripts/") -> MAX_SCRIPT_BYTES
                    entry.name.startsWith("assets/") -> MAX_ASSET_BYTES
                    else -> throw IllegalArgumentException("项目包包含不支持的文件：${entry.name}")
                }
                val bytes = readLimited(zip, limit)
                totalBytes += bytes.size
                require(totalBytes <= MAX_TOTAL_BYTES) { "项目包解压后总大小超过 20 MiB" }
                entries[entry.name] = bytes
                zip.closeEntry()
            }
        }

        val manifestBytes = entries["manifest.json"]
            ?: throw IllegalArgumentException("项目包缺少 manifest.json")
        val manifestText = decodeUtf8(manifestBytes, "项目包清单")
        val manifest = try {
            JSONObject(manifestText)
        } catch (error: Exception) {
            throw IllegalArgumentException("项目包清单格式无效", error)
        }
        require(manifest.optString("format") == "mobibot-project") { "不是 Mobibot 项目包" }
        require(manifest.optInt("version", -1) == 1) { "不支持的项目包版本" }

        val scriptName = validateName(manifest.optString("scriptName"))
        val scriptPath = "scripts/$scriptName.json"
        require(manifest.optString("scriptPath") == scriptPath) { "项目脚本路径与名称不匹配" }
        val scriptBytes = entries[scriptPath]
            ?: throw IllegalArgumentException("项目包缺少主脚本")
        require(scriptBytes.isNotEmpty()) { "项目主脚本为空" }
        val hasSize = manifest.has("scriptSizeBytes")
        val hasDigest = manifest.has("scriptSha256")
        require(hasSize == hasDigest) { "项目主脚本完整性字段不完整" }
        // Older v1 exports have neither field. New exports must validate both.
        if (hasSize) {
            require(manifest.optInt("scriptSizeBytes", -1) == scriptBytes.size) {
                "项目主脚本大小校验失败"
            }
            require(manifest.optString("scriptSha256") == sha256(scriptBytes)) {
                "项目主脚本 SHA-256 校验失败"
            }
        }
        val scriptContent = decodeUtf8(scriptBytes, "项目脚本")

        val rawAssets = manifest.optJSONArray("assets")
            ?: throw IllegalArgumentException("项目资源清单格式无效")
        require(rawAssets.length() <= MAX_ASSETS) { "项目资源不能超过 100 个" }
        val assets = mutableListOf<AndroidProjectAsset>()
        val expectedPaths = mutableSetOf("manifest.json", scriptPath)
        val seenNames = mutableSetOf<String>()
        for (index in 0 until rawAssets.length()) {
            val item = rawAssets.optJSONObject(index)
                ?: throw IllegalArgumentException("第 ${index + 1} 个项目资源清单无效")
            val name = validateName(item.optString("name"))
            val extension = validateExtension(item.optString("extension"))
            require(seenNames.add(name)) { "项目资源名称重复：$name" }
            val path = "assets/$name$extension"
            require(item.optString("path") == path) { "项目资源路径与名称不匹配：$name" }
            require(expectedPaths.add(path)) { "项目资源路径重复：$path" }
            val bytes = entries[path]
                ?: throw IllegalArgumentException("项目包缺少资源文件：$name")
            require(bytes.isNotEmpty()) { "项目资源为空：$name" }
            require(item.optInt("sizeBytes", -1) == bytes.size) { "项目资源大小校验失败：$name" }
            require(item.optString("sha256") == sha256(bytes)) { "项目资源 SHA-256 校验失败：$name" }
            assets += AndroidProjectAsset(name, extension, bytes)
        }
        require(entries.keys == expectedPaths) { "项目包包含未在清单中声明的文件" }
        return AndroidProjectBundle(scriptName, scriptContent, assets)
    }

    private fun validateEntryPath(path: String) {
        require(!path.startsWith("/") && !path.contains('\\') && !path.split('/').contains("..")) {
            "项目包包含不安全路径"
        }
        require(
            path == "manifest.json" ||
                path.matches(Regex("^scripts/[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}\\.json$")) ||
                path.matches(Regex("^assets/[\\u4e00-\\u9fffA-Za-z0-9_-]{1,40}\\.(png|jpg|jpeg|bmp|webp)$")),
        ) { "项目包包含不支持的路径：$path" }
    }

    private fun validateName(value: String): String {
        require(VALID_NAME.matches(value)) { "项目名称只能包含中文、英文、数字、下划线或连字符，长度 1～40" }
        return value
    }

    private fun validateExtension(value: String): String {
        val extension = value.lowercase()
        require(VALID_EXTENSIONS.contains(extension)) { "不支持的项目资源格式：$value" }
        return extension
    }

    private fun readLimited(input: InputStream, maxBytes: Int): ByteArray {
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(8192)
        var total = 0
        while (true) {
            val count = input.read(buffer)
            if (count < 0) break
            if (count == 0) continue
            total += count
            require(total <= maxBytes) { "项目包单文件超过大小限制" }
            output.write(buffer, 0, count)
        }
        return output.toByteArray()
    }

    private fun decodeUtf8(bytes: ByteArray, label: String): String {
        val decoder = Charsets.UTF_8.newDecoder()
            .onMalformedInput(java.nio.charset.CodingErrorAction.REPORT)
            .onUnmappableCharacter(java.nio.charset.CodingErrorAction.REPORT)
        return try {
            decoder.decode(java.nio.ByteBuffer.wrap(bytes)).toString()
        } catch (error: Exception) {
            throw IllegalArgumentException("$label 不是有效 UTF-8 文本", error)
        }
    }

    private class NonClosingOutputStream(output: OutputStream) : FilterOutputStream(output) {
        override fun close() {
            flush()
        }
    }

    private fun putEntry(zip: ZipOutputStream, path: String, bytes: ByteArray) {
        zip.putNextEntry(ZipEntry(path))
        zip.write(bytes)
        zip.closeEntry()
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") {
            "%02x".format(it)
        }
}
