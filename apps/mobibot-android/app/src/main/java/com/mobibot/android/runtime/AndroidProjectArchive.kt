package com.mobibot.android.runtime

import java.io.ByteArrayOutputStream
import java.io.FilterOutputStream
import java.io.InputStream
import java.io.IOException
import java.io.OutputStream
import java.security.DigestInputStream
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

internal data class AndroidProjectArchiveSnapshot(
    val project: AndroidProjectBundle,
    val sha256: String,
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
    private const val MAX_COMPRESSED_BYTES = MAX_TOTAL_BYTES + 1_048_576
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
            require(totalBytes <= MAX_TOTAL_BYTES) {
                "项目解压后总大小不能超过 20 MiB"
            }
            // The caller owns mutable ByteArrays. Hash and ZIP the same bounded snapshot,
            // even if a writer/callback changes the original bytes during output.
            val bytes = asset.content.copyOf()
            val path = "assets/$name$extension"
            val digest = sha256(bytes)
            manifestAssets.put(
                JSONObject()
                    .put("name", name)
                    .put("extension", extension)
                    .put("path", path)
                    .put("sha256", digest)
                    .put("sizeBytes", bytes.size),
            )
            path to bytes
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

    fun read(input: InputStream): AndroidProjectBundle = readWithCompressedLimit(input, MAX_COMPRESSED_BYTES)

    /** Hash the exact complete compressed stream decoded by the validated archive reader. */
    internal fun readSnapshot(input: InputStream): AndroidProjectArchiveSnapshot {
        val digest = MessageDigest.getInstance("SHA-256")
        val project = read(DigestInputStream(input, digest))
        return AndroidProjectArchiveSnapshot(
            project, digest.digest().joinToString("") { "%02x".format(it) },
        )
    }

    // A low output size alone does not bound input consumed by DEFLATE or ZIP extra fields.
    internal fun readWithCompressedLimit(input: InputStream, compressedByteLimit: Int): AndroidProjectBundle {
        val entries = linkedMapOf<String, ByteArray>()
        val entryEvidence = linkedMapOf<String, ProjectZipEntryEvidence>()
        var totalBytes = 0L
        var nextLocalOffset = 0
        val compressedInput = ProjectCompressedInput(input, compressedByteLimit)
        ZipInputStream(compressedInput).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                require(!entry.isDirectory) { "项目包不能包含目录条目" }
                require(entries.size < MAX_ENTRIES) { "项目包文件数量超过限制" }
                validateEntryPath(entry.name)
                require(!entries.containsKey(entry.name)) { "项目包包含重复文件：${entry.name}" }
                // Read the actual raw local header while it remains in the bounded tail.
                val local = compressedInput.localHeader(nextLocalOffset, entry.name, entry.method)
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
                // For data-descriptor entries Java fills these facts after the
                // full local payload was consumed and its CRC verified.
                if (entry.size != bytes.size.toLong() || entry.crc < 0 || entry.compressedSize < 0) {
                    throw IOException("项目 ZIP 本地文件完整性信息缺失")
                }
                val evidence = ProjectZipEntryEvidence(
                    entry.method, entry.crc, entry.compressedSize, entry.size,
                    local.offset, local.flags,
                )
                entryEvidence[entry.name] = evidence
                nextLocalOffset = compressedInput.finishLocalEntry(local, evidence)
            }
            compressedInput.requireCompleteContainer(entryEvidence, nextLocalOffset)
        }

        val manifestBytes = entries["manifest.json"]
            ?: throw IllegalArgumentException("项目包缺少 manifest.json")
        val manifestText = decodeUtf8(manifestBytes, "项目包清单")
        // Android and JVM JSONObject implementations differ on duplicate keys and leniency.
        StrictAndroidJsonObject.requireValid(manifestText)
        val manifest = try {
            JSONObject(manifestText)
        } catch (error: Exception) {
            throw IllegalArgumentException("项目包清单格式无效", error)
        }
        require(manifest.stringField("format") == "mobibot-project") { "不是 Mobibot 项目包" }
        require(manifest.integerField("version") == 1L) { "不支持的项目包版本" }

        val scriptName = validateName(manifest.stringField("scriptName"))
        val scriptPath = "scripts/$scriptName.json"
        require(manifest.stringField("scriptPath") == scriptPath) { "项目脚本路径与名称不匹配" }
        val scriptBytes = entries[scriptPath]
            ?: throw IllegalArgumentException("项目包缺少主脚本")
        require(scriptBytes.isNotEmpty()) { "项目主脚本为空" }
        val hasSize = manifest.has("scriptSizeBytes")
        val hasDigest = manifest.has("scriptSha256")
        require(hasSize == hasDigest) { "项目主脚本完整性字段不完整" }
        // Older v1 exports have neither field. New exports must validate both.
        if (hasSize) {
            require(manifest.integerField("scriptSizeBytes") == scriptBytes.size.toLong()) {
                "项目主脚本大小校验失败"
            }
            require(manifest.stringField("scriptSha256") == sha256(scriptBytes)) {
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
            val name = validateName(item.stringField("name"))
            val extension = validateExtension(item.stringField("extension"))
            require(seenNames.add(name)) { "项目资源名称重复：$name" }
            val path = "assets/$name$extension"
            require(item.stringField("path") == path) { "项目资源路径与名称不匹配：$name" }
            require(expectedPaths.add(path)) { "项目资源路径重复：$path" }
            val bytes = entries[path]
                ?: throw IllegalArgumentException("项目包缺少资源文件：$name")
            require(bytes.isNotEmpty()) { "项目资源为空：$name" }
            require(item.integerField("sizeBytes") == bytes.size.toLong()) { "项目资源大小校验失败：$name" }
            require(item.stringField("sha256") == sha256(bytes)) { "项目资源 SHA-256 校验失败：$name" }
            assets += AndroidProjectAsset(name, extension, bytes)
        }
        require(entries.keys == expectedPaths) { "项目包包含未在清单中声明的文件" }
        return AndroidProjectBundle(scriptName, scriptContent, assets)
    }

    // JSONObject.optString/optInt coerce numbers and strings, and even
    // truncate fractional sizes. The archive integrity fields are typed facts.
    private fun JSONObject.stringField(key: String): String =
        opt(key) as? String ?: throw IllegalArgumentException("项目包字段必须为字符串：$key")

    private fun JSONObject.integerField(key: String): Long = when (val value = opt(key)) {
        is Int -> value.toLong()
        is Long -> value
        else -> throw IllegalArgumentException("项目包字段必须为整数：$key")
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

internal data class ProjectZipEntryEvidence(
    val method: Int, val crc: Long, val compressedSize: Long, val size: Long,
    val localOffset: Int, val flags: Int,
)

internal data class ProjectZipLocalHeader(val offset: Int, val dataOffset: Int, val flags: Int)

/** Counts raw compressed bytes as they enter the ZIP parser, including header overhead. */
internal class ProjectCompressedInput(
    private val source: InputStream,
    private val limit: Int,
) : InputStream() {
    private var consumed = 0
    private var exceeded = false
    companion object {
        // Project ZIPs have at most 102 short-path entries; a 1 MiB directory
        // budget allows ordinary ZIP metadata without retaining all raw input.
        private const val MAX_CENTRAL_DIRECTORY_BYTES = 1_048_576
        private const val MAX_EOCD_BYTES = 65_535 + 22
    }

    private val tail = ByteArray(MAX_CENTRAL_DIRECTORY_BYTES + MAX_EOCD_BYTES)
    init {
        require(limit > 0) { "压缩项目包大小限制无效" }
    }

    override fun read(): Int {
        if (exceeded) throw IOException("项目压缩文件超过大小限制")
        val value = source.read()
        if (value < 0) return -1
        if (consumed >= limit) {
            exceeded = true
            throw IOException("项目压缩文件超过大小限制")
        }
        tail[consumed % tail.size] = value.toByte()
        consumed++
        return value
    }

    override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
        if (offset < 0 || length < 0 || offset > buffer.size - length) {
            throw IndexOutOfBoundsException("输入缓冲区范围无效")
        }
        if (length == 0) return 0
        if (exceeded) throw IOException("项目压缩文件超过大小限制")
        val remaining = limit - consumed
        if (remaining == 0) return read()
        val count = source.read(buffer, offset, minOf(length, remaining))
        if (count < 0) return -1
        if (count == 0) {
            val single = read()
            if (single < 0) return -1
            buffer[offset] = single.toByte()
            return 1
        }
        var copied = 0
        while (copied < count) {
            val ringOffset = (consumed + copied) % tail.size
            val chunk = minOf(count - copied, tail.size - ringOffset)
            buffer.copyInto(tail, ringOffset, offset + copied, offset + copied + chunk)
            copied += chunk
        }
        consumed += count
        return count
    }

    private fun byte(index: Int): Int = tail[index % tail.size].toInt() and 0xff
    private fun short(index: Int): Int = byte(index) or (byte(index + 1) shl 8)
    private fun uint(index: Int): Long = short(index).toLong() or (short(index + 2).toLong() shl 16)

    private fun hasRawRange(offset: Int, length: Int): Boolean =
        offset >= maxOf(0, consumed - tail.size) && length >= 0 &&
            offset.toLong() + length <= consumed.toLong()

    fun localHeader(offset: Int, expectedName: String, expectedMethod: Int): ProjectZipLocalHeader {
        if (!hasRawRange(offset, 30) || uint(offset) != 0x04034b50L) {
            throw IOException("项目 ZIP 本地文件头偏移不一致")
        }
        val flags = short(offset + 6)
        val nameLength = short(offset + 26)
        val extraLength = short(offset + 28)
        val headerLength = 30 + nameLength + extraLength
        if (nameLength == 0 || !hasRawRange(offset, headerLength) ||
            short(offset + 8) != expectedMethod || (flags and 0x0041) != 0
        ) throw IOException("项目 ZIP 本地文件头无效")
        val nameBytes = ByteArray(nameLength) { tail[(offset + 30 + it) % tail.size] }
        val name = try {
            Charsets.UTF_8.newDecoder()
                .onMalformedInput(java.nio.charset.CodingErrorAction.REPORT)
                .onUnmappableCharacter(java.nio.charset.CodingErrorAction.REPORT)
                .decode(java.nio.ByteBuffer.wrap(nameBytes)).toString()
        } catch (error: java.nio.charset.CharacterCodingException) {
            throw IOException("项目 ZIP 本地文件名编码无效", error)
        }
        if (name != expectedName) throw IOException("项目 ZIP 本地文件名与解析结果不一致")
        return ProjectZipLocalHeader(offset, offset + headerLength, flags)
    }

    fun finishLocalEntry(header: ProjectZipLocalHeader, evidence: ProjectZipEntryEvidence): Int {
        val dataEndLong = header.dataOffset.toLong() + evidence.compressedSize
        if (dataEndLong > consumed.toLong() || dataEndLong < header.dataOffset) {
            throw IOException("项目 ZIP 本地压缩数据范围无效")
        }
        val dataEnd = dataEndLong.toInt()
        if ((header.flags and 0x0008) == 0) return dataEnd

        // Data descriptors can omit the signature, and size fields may be
        // 32-bit or ZIP64. Consume only a uniquely verified exact descriptor.
        val lengths = mutableSetOf<Int>()
        for (signature in listOf(false, true)) {
            val prefix = if (signature) 4 else 0
            if (signature && (!hasRawRange(dataEnd, 4) || uint(dataEnd) != 0x08074b50L)) continue
            val position = dataEnd + prefix
            if (hasRawRange(position, 12) && uint(position) == evidence.crc &&
                uint(position + 4) == evidence.compressedSize && uint(position + 8) == evidence.size
            ) lengths.add(prefix + 12)
            if (hasRawRange(position, 20) && uint(position) == evidence.crc &&
                uint(position + 4) == evidence.compressedSize && uint(position + 8) == 0L &&
                uint(position + 12) == evidence.size && uint(position + 16) == 0L
            ) lengths.add(prefix + 20)
        }
        if (lengths.size != 1) throw IOException("项目 ZIP 数据描述符缺失或歧义")
        return dataEnd + lengths.single()
    }

    /** Compare every central entry to the independently read local entry facts. */
    private fun directoryMatches(
        start: Int, end: Int, evidence: Map<String, ProjectZipEntryEvidence>,
        expectedCentralOffset: Int,
    ): Boolean {
        if (start != expectedCentralOffset) return false
        if (start < maxOf(0, consumed - tail.size) || start >= end) return false
        val names = mutableSetOf<String>()
        val offsets = mutableSetOf<Long>()
        var position = start
        while (position < end) {
            if (end - position < 46 || uint(position) != 0x02014b50L) return false
            val nameLength = short(position + 28)
            val extraLength = short(position + 30)
            val commentLength = short(position + 32)
            val next = position.toLong() + 46L + nameLength + extraLength + commentLength
            if (nameLength == 0 || next > end || short(position + 34) != 0) return false
            val flags = short(position + 8)
            if ((flags and 0x0041) != 0) return false // encrypted/strong encryption
            val nameBytes = ByteArray(nameLength) { tail[(position + 46 + it) % tail.size] }
            val name = try {
                Charsets.UTF_8.newDecoder()
                    .onMalformedInput(java.nio.charset.CodingErrorAction.REPORT)
                    .onUnmappableCharacter(java.nio.charset.CodingErrorAction.REPORT)
                    .decode(java.nio.ByteBuffer.wrap(nameBytes)).toString()
            } catch (_: java.nio.charset.CharacterCodingException) {
                return false
            }
            val expected = evidence[name] ?: return false
            val localOffset = uint(position + 42)
            if (!names.add(name) || !offsets.add(localOffset) || localOffset + 30L > start ||
                localOffset != expected.localOffset.toLong() || flags != expected.flags ||
                short(position + 10) != expected.method ||
                uint(position + 16) != expected.crc ||
                uint(position + 20) != expected.compressedSize ||
                uint(position + 24) != expected.size
            ) return false
            position = next.toInt()
        }
        return position == end && names == evidence.keys
    }

    /** Validate the bounded central directory, not just the EOCD count and first signature. */
    fun requireCompleteContainer(
        evidence: Map<String, ProjectZipEntryEvidence>, expectedCentralOffset: Int,
    ) {
        val buffer = ByteArray(8192)
        while (read(buffer, 0, buffer.size) >= 0) {
            // Drain through the same compressed limit even after local entries end.
        }
        val firstEocd = maxOf(0, consumed - MAX_EOCD_BYTES)
        var sawTerminalSignature = false
        for (offset in consumed - 22 downTo firstEocd) {
            if (uint(offset) != 0x06054b50L || offset + 22 + short(offset + 20) != consumed) continue
            sawTerminalSignature = true
            val directorySize = uint(offset + 12)
            val directoryOffset = uint(offset + 16)
            if (short(offset + 4) != 0 || short(offset + 6) != 0 ||
                short(offset + 8) != evidence.size || short(offset + 10) != evidence.size ||
                directorySize < 46L * evidence.size || directorySize > MAX_CENTRAL_DIRECTORY_BYTES ||
                directoryOffset <= 0L || directoryOffset + directorySize != offset.toLong()
            ) continue
            if (directoryMatches(directoryOffset.toInt(), offset, evidence, expectedCentralOffset)) return
        }
        throw IOException(if (sawTerminalSignature) "项目 ZIP 中央目录与本地文件记录不一致" else "项目 ZIP 缺少完整中央目录终止记录")
    }

    override fun close() = source.close()
}
