package com.mobibot.android.runtime

import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.nio.ByteBuffer
import java.nio.CharBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets

object AndroidScriptTransfer {
    fun readUtf8(input: InputStream, maxBytes: Int = AndroidScriptStore.MAX_SCRIPT_BYTES): String {
        require(maxBytes > 0) { "文件大小限制必须大于 0" }
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(8192)
        var total = 0
        while (true) {
            val count = input.read(buffer)
            if (count < 0) break
            if (count == 0) {
                val single = input.read()
                if (single < 0) break
                require(total < maxBytes) { "脚本文件超过 ${maxBytes} 字节限制" }
                output.write(single)
                total++
                continue
            }
            require(count <= maxBytes - total) { "脚本文件超过 ${maxBytes} 字节限制" }
            total += count
            output.write(buffer, 0, count)
        }
        require(total > 0) { "脚本文件为空" }
        val decoder = StandardCharsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT)
        return decoder.decode(ByteBuffer.wrap(output.toByteArray())).toString()
    }

    fun writeUtf8(output: OutputStream, content: String, maxBytes: Int = AndroidScriptStore.MAX_SCRIPT_BYTES) {
        output.write(encodeUtf8(content, maxBytes))
        output.flush()
    }

    internal fun encodeUtf8(content: String, maxBytes: Int): ByteArray {
        require(maxBytes > 0) { "文件大小限制必须大于 0" }
        require(content.isNotEmpty()) { "脚本内容为空" }
        require(content.length <= maxBytes) { "脚本文件超过 ${maxBytes} 字节限制" }
        val encoded = try {
            StandardCharsets.UTF_8.newEncoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .encode(CharBuffer.wrap(content))
        } catch (error: CharacterCodingException) {
            throw IllegalArgumentException("脚本内容不是有效 UTF-8 文本", error)
        }
        require(encoded.remaining() <= maxBytes) { "脚本文件超过 ${maxBytes} 字节限制" }
        return ByteArray(encoded.remaining()).also { encoded.get(it) }
    }
}
