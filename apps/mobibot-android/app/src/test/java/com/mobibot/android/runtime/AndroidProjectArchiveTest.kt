package com.mobibot.android.runtime

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidProjectArchiveTest {
    @Test
    fun writesAndReadsChineseProjectWithImageAssets() {
        val project = AndroidProjectBundle(
            scriptName = "登录流程",
            scriptContent = """{"version":1,"name":"登录流程","steps":[]}""",
            assets = listOf(
                AndroidProjectAsset("登录按钮", ".png", byteArrayOf(1, 2, 3, 4)),
                AndroidProjectAsset("成功提示", ".webp", byteArrayOf(5, 6, 7)),
            ),
        )
        val output = ByteArrayOutputStream()

        AndroidProjectArchive.write(output, project)
        val restored = AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray()))

        assertEquals(project.scriptName, restored.scriptName)
        assertEquals(project.scriptContent, restored.scriptContent)
        assertEquals(project.assets.size, restored.assets.size)
        assertEquals(project.assets[0].name, restored.assets[0].name)
        assertEquals(project.assets[0].content.toList(), restored.assets[0].content.toList())
        assertEquals(project.assets[1].extension, restored.assets[1].extension)
    }

    @Test
    fun rejectsUnsafeNamesUnsupportedExtensionsAndDuplicateAssets() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.write(
                ByteArrayOutputStream(),
                AndroidProjectBundle("../escape", "{}", emptyList()),
            )
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.write(
                ByteArrayOutputStream(),
                AndroidProjectBundle(
                    "demo", "{}",
                    listOf(AndroidProjectAsset("icon", ".svg", byteArrayOf(1))),
                ),
            )
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.write(
                ByteArrayOutputStream(),
                AndroidProjectBundle(
                    "demo", "{}",
                    listOf(
                        AndroidProjectAsset("icon", ".png", byteArrayOf(1)),
                        AndroidProjectAsset("icon", ".jpg", byteArrayOf(2)),
                    ),
                ),
            )
        }
    }

    @Test
    fun rejectsZipTraversalPaths() {
        val output = ByteArrayOutputStream()
        ZipOutputStream(output).use { zip ->
            zip.putNextEntry(ZipEntry("../manifest.json"))
            zip.write("{}".toByteArray())
            zip.closeEntry()
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray()))
        }
    }

    @Test
    fun rejectsTamperedAssetEvenWhenManifestIsUnchanged() {
        val output = ByteArrayOutputStream()
        AndroidProjectArchive.write(
            output,
            AndroidProjectBundle(
                "demo", "{}",
                listOf(AndroidProjectAsset("button", ".png", byteArrayOf(1, 2, 3))),
            ),
        )
        val entries = linkedMapOf<String, ByteArray>()
        ZipInputStream(ByteArrayInputStream(output.toByteArray())).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                entries[entry.name] = zip.readBytes()
            }
        }
        entries["assets/button.png"] = byteArrayOf(9, 9, 9)
        val tampered = ByteArrayOutputStream()
        ZipOutputStream(tampered).use { zip ->
            entries.forEach { (name, bytes) ->
                zip.putNextEntry(ZipEntry(name))
                zip.write(bytes)
                zip.closeEntry()
            }
        }

        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(tampered.toByteArray()))
        }
    }

    @Test
    fun rejectsOversizedScriptAndProjectAssetCount() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.write(
                ByteArrayOutputStream(),
                AndroidProjectBundle(
                    "demo", "x".repeat(AndroidProjectArchive.MAX_SCRIPT_BYTES + 1), emptyList()
                ),
            )
        }
        val tooManyAssets = (0..AndroidProjectArchive.MAX_ASSETS).map {
            AndroidProjectAsset("asset$it", ".png", byteArrayOf(1))
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.write(
                ByteArrayOutputStream(), AndroidProjectBundle("demo", "{}", tooManyAssets)
            )
        }
    }

    @Test
    fun writeDoesNotCloseCallerOwnedOutputStream() {
        class TrackingOutputStream : ByteArrayOutputStream() {
            var wasClosed = false
            override fun close() {
                wasClosed = true
                super.close()
            }
        }
        val output = TrackingOutputStream()
        AndroidProjectArchive.write(
            output,
            AndroidProjectBundle("demo", "{}", emptyList()),
        )

        assertEquals(false, output.wasClosed)
        output.write(1)
    }

    @Test
    fun rejectsManifestWithMalformedUtf8EvenWhenRequiredFieldsAreValid() {
        val prefix = """{"format":"mobibot-project","version":1,"scriptName":"demo","scriptPath":"scripts/demo.json","assets":[],"ignored":" """
            .toByteArray(Charsets.UTF_8)
        val suffix = """ "}""".toByteArray(Charsets.UTF_8)
        val manifest = prefix + byteArrayOf(0xC3.toByte(), 0x28) + suffix
        val output = ByteArrayOutputStream()
        ZipOutputStream(output).use { zip ->
            zip.putNextEntry(ZipEntry("manifest.json"))
            zip.write(manifest)
            zip.closeEntry()
            zip.putNextEntry(ZipEntry("scripts/demo.json"))
            zip.write("{}".toByteArray(Charsets.UTF_8))
            zip.closeEntry()
        }

        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray()))
        }
    }


    @Test
    fun invalidAssetManifestErrorIncludesTheActualOneBasedIndex() {
        val output = ByteArrayOutputStream()
        val manifest = """{"format":"mobibot-project","version":1,"scriptName":"demo","scriptPath":"scripts/demo.json","assets":["not-an-object"]}"""
        ZipOutputStream(output).use { zip ->
            zip.putNextEntry(ZipEntry("manifest.json"))
            zip.write(manifest.toByteArray(Charsets.UTF_8))
            zip.closeEntry()
            zip.putNextEntry(ZipEntry("scripts/demo.json"))
            zip.write("{}".toByteArray(Charsets.UTF_8))
            zip.closeEntry()
        }

        val error = assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray()))
        }
        org.junit.Assert.assertTrue(error.message.orEmpty().contains("第 1 个"))
    }

    @Test
    fun malformedUnicodeCannotSilentlyChangeExportedProjectScript() {
        val output = ByteArrayOutputStream()
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.write(output, AndroidProjectBundle("demo", "\uD800", emptyList()))
        }
        assertEquals(0, output.size())
    }

    @Test
    fun newManifestDetectsScriptReplacementEvenWhenZipCrcIsRecomputed() {
        val output = ByteArrayOutputStream()
        AndroidProjectArchive.write(output, AndroidProjectBundle("demo", """{"steps":[1]}""", emptyList()))
        val entries = linkedMapOf<String, ByteArray>()
        ZipInputStream(ByteArrayInputStream(output.toByteArray())).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                entries[entry.name] = zip.readBytes()
            }
        }
        entries["scripts/demo.json"] = """{"steps":[2]}""".toByteArray()
        val modified = ByteArrayOutputStream()
        ZipOutputStream(modified).use { zip ->
            entries.forEach { (name, bytes) ->
                zip.putNextEntry(ZipEntry(name))
                zip.write(bytes)
                zip.closeEntry()
            }
        }
        val error = assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(modified.toByteArray()))
        }
        org.junit.Assert.assertTrue(error.message.orEmpty().contains("SHA-256"))
    }

    @Test
    fun legacyV1ArchiveWithoutScriptIntegrityFieldsRemainsReadable() {
        val output = ByteArrayOutputStream()
        val manifest = """{"format":"mobibot-project","version":1,"scriptName":"demo","scriptPath":"scripts/demo.json","assets":[]}"""
        ZipOutputStream(output).use { zip ->
            zip.putNextEntry(ZipEntry("manifest.json"))
            zip.write(manifest.toByteArray())
            zip.closeEntry()
            zip.putNextEntry(ZipEntry("scripts/demo.json"))
            zip.write("{}".toByteArray())
            zip.closeEntry()
        }
        assertEquals("{}", AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray())).scriptContent)
    }

    @Test
    fun rejectsCoercedManifestFieldsEvenWhenPathsAndDigestsMatch() {
        val script = "{}".toByteArray(Charsets.UTF_8)
        val asset = byteArrayOf(1, 2, 3)
        fun sha(bytes: ByteArray): String =
            java.security.MessageDigest.getInstance("SHA-256").digest(bytes)
                .joinToString("") { "%02x".format(it) }
        fun archive(version: String, scriptName: String, rawScriptName: String,
                    scriptSize: String, assetName: String, rawAssetName: String, assetSize: String): ByteArray {
            val scriptPath = "scripts/$scriptName.json"
            val assetPath = "assets/$assetName.png"
            val manifest = """{"format":"mobibot-project","version":$version,"scriptName":$rawScriptName,"scriptPath":"$scriptPath","scriptSizeBytes":$scriptSize,"scriptSha256":"${sha(script)}","assets":[{"name":$rawAssetName,"extension":".png","path":"$assetPath","sizeBytes":$assetSize,"sha256":"${sha(asset)}"}]}"""
            val output = ByteArrayOutputStream()
            ZipOutputStream(output).use { zip ->
                mapOf("manifest.json" to manifest.toByteArray(), scriptPath to script, assetPath to asset)
                    .forEach { (name, bytes) ->
                        zip.putNextEntry(ZipEntry(name))
                        zip.write(bytes)
                        zip.closeEntry()
                    }
            }
            return output.toByteArray()
        }
        fun project(version: String = "1", scriptSize: String = "2", assetSize: String = "3") =
            archive(version, "demo", "\"demo\"", scriptSize, "button", "\"button\"", assetSize)
        assertEquals("demo", AndroidProjectArchive.read(ByteArrayInputStream(project())).scriptName)
        listOf(
            project(version = "\"1\""),
            project(version = "1.5"),
            project(scriptSize = "\"2\""),
            project(scriptSize = "2.5"),
            project(assetSize = "\"3\""),
            project(assetSize = "3.5"),
            archive("1", "123", "123", "2", "button", "\"button\"", "3"),
            archive("1", "demo", "\"demo\"", "2", "456", "456", "3"),
        ).forEach { malformed ->
            assertThrows(IllegalArgumentException::class.java) {
                AndroidProjectArchive.read(ByteArrayInputStream(malformed))
            }
        }
    }

    @Test
    fun rejectsIncompleteNewScriptIntegrityMetadata() {
        val output = ByteArrayOutputStream()
        val manifest = """{"format":"mobibot-project","version":1,"scriptName":"demo","scriptPath":"scripts/demo.json","scriptSizeBytes":2,"assets":[]}"""
        ZipOutputStream(output).use { zip ->
            zip.putNextEntry(ZipEntry("manifest.json"))
            zip.write(manifest.toByteArray())
            zip.closeEntry()
            zip.putNextEntry(ZipEntry("scripts/demo.json"))
            zip.write("{}".toByteArray())
            zip.closeEntry()
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray()))
        }
    }
    @Test
    fun archiveHashesAndWritesSameBytesWhenCallerMutatesAssetDuringOutput() {
        val source = byteArrayOf(1, 2, 3)
        val project = AndroidProjectBundle(
            "demo", "{}", listOf(AndroidProjectAsset("icon", ".png", source)),
        )
        val output = object : ByteArrayOutputStream() {
            private var mutated = false
            private fun mutateOnce() {
                if (!mutated) {
                    mutated = true
                    source.fill(9)
                }
            }
            override fun write(value: Int) {
                mutateOnce()
                super.write(value)
            }
            override fun write(bytes: ByteArray, offset: Int, length: Int) {
                mutateOnce()
                super.write(bytes, offset, length)
            }
        }
        AndroidProjectArchive.write(output, project)
        assertEquals(listOf<Byte>(9, 9, 9), source.toList())
        val restored = AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray()))
        assertEquals(listOf<Byte>(1, 2, 3), restored.assets.single().content.toList())
    }
    @Test
    fun compressedInputBudgetCannotBeBypassedByBulkOrSingleReads() {
        val input = ProjectCompressedInput(ByteArrayInputStream(byteArrayOf(1, 2, 3, 4)), 3)
        val buffer = ByteArray(8)
        assertEquals(1, input.read())
        assertEquals(2, input.read(buffer, 2, 6))
        assertEquals(0, input.read(buffer, 0, 0))
        assertThrows(IOException::class.java) { input.read(buffer, 0, 1) }
        assertThrows(IOException::class.java) { input.read() }
        val exact = ProjectCompressedInput(ByteArrayInputStream(byteArrayOf(1, 2)), 2)
        assertEquals(2, exact.read(buffer, 0, buffer.size))
        assertEquals(-1, exact.read())
    }

    @Test
    fun realZipParserStopsAtCompressedByteBoundaryAndClosesInput() {
        val output = ByteArrayOutputStream()
        val project = AndroidProjectBundle("demo", "{}", emptyList())
        AndroidProjectArchive.write(output, project)
        val raw = output.toByteArray()
        val source = object : ByteArrayInputStream(raw) {
            var closed = false
            override fun close() {
                closed = true
                super.close()
            }
        }
        assertThrows(IOException::class.java) {
            AndroidProjectArchive.readWithCompressedLimit(source, 32)
        }
        org.junit.Assert.assertTrue(source.closed)
        assertEquals("{}", AndroidProjectArchive.read(ByteArrayInputStream(raw)).scriptContent)
    }
    @Test
    fun rejectsTruncatedCentralDirectoryAndTrailingBytesDespiteValidLocalEntries() {
        val output = ByteArrayOutputStream()
        AndroidProjectArchive.write(output, AndroidProjectBundle("demo", "{}", emptyList()))
        val raw = output.toByteArray()
        val central = (0..raw.size - 4).first { index ->
            raw[index] == 0x50.toByte() && raw[index + 1] == 0x4b.toByte() &&
                raw[index + 2] == 0x01.toByte() && raw[index + 3] == 0x02.toByte()
        }
        assertTrueLocalEntriesReadable(raw.copyOf(central))
        assertThrows(IOException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(raw.copyOf(central)))
        }
        assertThrows(IOException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(raw + byteArrayOf(1, 2, 3)))
        }
        assertEquals("{}", AndroidProjectArchive.read(ByteArrayInputStream(raw)).scriptContent)
    }

    private fun assertTrueLocalEntriesReadable(raw: ByteArray) {
        var count = 0
        ZipInputStream(ByteArrayInputStream(raw)).use { zip ->
            while (zip.nextEntry != null) {
                zip.readBytes()
                zip.closeEntry()
                count++
            }
        }
        assertEquals(2, count)
    }
    @Test
    fun validZipCommentWithFalseEocdSignatureIsAccepted() {
        val output = ByteArrayOutputStream()
        AndroidProjectArchive.write(output, AndroidProjectBundle("demo", "{}", emptyList()))
        val raw = output.toByteArray()
        val comment = ByteArray(26)
        comment[0] = 0x50
        comment[1] = 0x4b
        comment[2] = 0x05
        comment[3] = 0x06
        comment[20] = 4
        // This false signature's apparent comment length matches the tail, but its
        // directory facts do not. The genuine earlier EOCD remains authoritative.
        raw[raw.size - 2] = comment.size.toByte()
        raw[raw.size - 1] = 0
        assertEquals("{}", AndroidProjectArchive.read(ByteArrayInputStream(raw + comment)).scriptContent)
    }
    @Test
    fun terminalTailRingWrapsForLargerValidProject() {
        val content = ByteArray(1_200_000).also { java.util.Random(17L).nextBytes(it) }
        val output = ByteArrayOutputStream()
        AndroidProjectArchive.write(output, AndroidProjectBundle(
            "demo", "{}", listOf(AndroidProjectAsset("icon", ".png", content))
        ))
        org.junit.Assert.assertTrue(output.size() > 1_114_133)
        val restored = AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray()))
        org.junit.Assert.assertArrayEquals(content, restored.assets.single().content)
    }
    @Test
    fun duplicateManifestFieldsAreRejectedBeforePlatformJsonParsing() {
        val output = ByteArrayOutputStream()
        ZipOutputStream(output).use { zip ->
            zip.putNextEntry(ZipEntry("manifest.json"))
            val manifest = """{"format":"mobibot-project","version":1,"versi\u006fn":1,"scriptName":"demo","scriptPath":"scripts/demo.json","assets":[]}"""
            zip.write(manifest.toByteArray())
            zip.closeEntry()
            zip.putNextEntry(ZipEntry("scripts/demo.json"))
            zip.write("{}".toByteArray())
            zip.closeEntry()
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(output.toByteArray()))
        }
    }

    @Test
    fun rejectsCentralEntryContradictionsDespiteValidLocalManifestAndCrc() {
        val output = ByteArrayOutputStream()
        AndroidProjectArchive.write(output, AndroidProjectBundle("demo", "{}", emptyList()))
        val raw = output.toByteArray()
        fun short(data: ByteArray, at: Int): Int =
            (data[at].toInt() and 0xff) or ((data[at + 1].toInt() and 0xff) shl 8)
        fun uint(data: ByteArray, at: Int): Int =
            short(data, at) or (short(data, at + 2) shl 16)
        val central = uint(raw, raw.size - 22 + 16)
        val second = central + 46 + short(raw, central + 28) +
            short(raw, central + 30) + short(raw, central + 32)
        // First and second names/CRC/sizes/method and signature are all
        // central-only changes: the local ZIP entries still decode normally.
        for (offset in listOf(central + 46, central + 16, central + 20, central + 24,
            central + 10, second, second + 16, second + 34)) {
            val malformed = raw.copyOf()
            malformed[offset] = (malformed[offset].toInt() xor 1).toByte()
            assertTrueLocalEntriesReadable(malformed)
            assertThrows(IOException::class.java) {
                AndroidProjectArchive.read(ByteArrayInputStream(malformed))
            }
        }
        val duplicateOffset = raw.copyOf()
        raw.copyInto(duplicateOffset, second + 42, central + 42, central + 46)
        assertTrueLocalEntriesReadable(duplicateOffset)
        assertThrows(IOException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(duplicateOffset))
        }
        assertEquals("{}", AndroidProjectArchive.read(ByteArrayInputStream(raw)).scriptContent)
    }

    @Test
    fun validatedArchiveSnapshotHashesExactlyTheDecodedCompressedBytes() {
        val original = AndroidProjectBundle("demo", """{"id":1}""", emptyList())
        val replacement = AndroidProjectBundle("demo", """{"id":2}""", emptyList())
        fun encoded(project: AndroidProjectBundle): ByteArray =
            ByteArrayOutputStream().also { AndroidProjectArchive.write(it, project) }.toByteArray()
        fun sha(bytes: ByteArray): String =
            java.security.MessageDigest.getInstance("SHA-256").digest(bytes)
                .joinToString("") { "%02x".format(it) }

        val oldBytes = encoded(original)
        val replacementBytes = encoded(replacement)
        val source = object : ByteArrayInputStream(oldBytes) {
            override fun read(buffer: ByteArray, offset: Int, length: Int): Int =
                super.read(buffer, offset, minOf(length, 7))
        }
        val snapshot = AndroidProjectArchive.readSnapshot(source)
        assertEquals(original.scriptContent, snapshot.project.scriptContent)
        assertEquals(sha(oldBytes), snapshot.sha256)
        org.junit.Assert.assertNotEquals(sha(replacementBytes), snapshot.sha256)
    }


    @Test
    fun rejectsDistinctButMisboundCentralLocalOffsets() {
        val raw = ByteArrayOutputStream().also {
            AndroidProjectArchive.write(it, AndroidProjectBundle("demo", """{"steps":[]}""", emptyList()))
        }.toByteArray()
        fun short(offset: Int): Int = (raw[offset].toInt() and 0xff) or
            ((raw[offset + 1].toInt() and 0xff) shl 8)
        fun uint(offset: Int): Int = short(offset) or (short(offset + 2) shl 16)
        val central = uint(raw.size - 22 + 16)
        val second = central + 46 + short(central + 28) + short(central + 30) + short(central + 32)
        val swapped = raw.copyOf()
        raw.copyInto(swapped, central + 42, second + 42, second + 46)
        raw.copyInto(swapped, second + 42, central + 42, central + 46)
        assertTrueLocalEntriesReadable(swapped)
        assertThrows(IOException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(swapped))
        }
        val shifted = raw.copyOf()
        shifted[central + 42] = 1
        assertTrueLocalEntriesReadable(shifted)
        assertThrows(IOException::class.java) {
            AndroidProjectArchive.read(ByteArrayInputStream(shifted))
        }
        assertEquals("demo", AndroidProjectArchive.read(ByteArrayInputStream(raw)).scriptName)
    }

}
