package com.mobibot.android.runtime

import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.nio.ByteBuffer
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
            if (count == 0) continue
            total += count
            require(total <= maxBytes) { "脚本文件超过 ${maxBytes} 字节限制" }
            output.write(buffer, 0, count)
        }
        require(total > 0) { "脚本文件为空" }
        val decoder = StandardCharsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT)
        return decoder.decode(ByteBuffer.wrap(output.toByteArray())).toString()
    }

    fun writeUtf8(output: OutputStream, content: String, maxBytes: Int = AndroidScriptStore.MAX_SCRIPT_BYTES) {
        require(maxBytes > 0) { "文件大小限制必须大于 0" }
        val bytes = content.toByteArray(StandardCharsets.UTF_8)
        require(bytes.isNotEmpty()) { "脚本内容为空" }
        require(bytes.size <= maxBytes) { "脚本文件超过 ${maxBytes} 字节限制" }
        output.write(bytes)
        output.flush()
    }
}
