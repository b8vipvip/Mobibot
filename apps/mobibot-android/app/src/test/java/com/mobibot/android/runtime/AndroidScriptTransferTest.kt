package com.mobibot.android.runtime

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.nio.charset.StandardCharsets
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class AndroidScriptTransferTest {
    @Test
    fun readsAndWritesUtf8IncludingChinese() {
        val source = """{"name":"自动登录","steps":[]}"""
        val output = ByteArrayOutputStream()
        AndroidScriptTransfer.writeUtf8(output, source)

        assertEquals(source, AndroidScriptTransfer.readUtf8(ByteArrayInputStream(output.toByteArray())))
    }

    @Test
    fun rejectsEmptyInput() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScriptTransfer.readUtf8(ByteArrayInputStream(ByteArray(0)))
        }
    }

    @Test
    fun rejectsOversizedInputBeforeReturningContent() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScriptTransfer.readUtf8(ByteArrayInputStream(ByteArray(9)), maxBytes = 8)
        }
    }

    @Test
    fun rejectsMalformedUtf8() {
        assertThrows(Exception::class.java) {
            AndroidScriptTransfer.readUtf8(ByteArrayInputStream(byteArrayOf(0xC3.toByte(), 0x28)))
        }
    }

    @Test
    fun rejectsOversizedOutput() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScriptTransfer.writeUtf8(ByteArrayOutputStream(), "123456789", maxBytes = 8)
        }
    }

    @Test
    fun rejectsNonPositiveOutputSizeLimit() {
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScriptTransfer.writeUtf8(ByteArrayOutputStream(), "{}", maxBytes = 0)
        }
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScriptTransfer.writeUtf8(ByteArrayOutputStream(), "{}", maxBytes = -1)
        }
    }

    @Test
    fun exportRejectsMalformedUnicodeBeforeWritingAnyBytes() {
        val output = ByteArrayOutputStream()
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScriptTransfer.writeUtf8(output, "\uD800")
        }
        assertEquals(0, output.size())
    }

    @Test
    fun zeroLengthBulkReadsStillConsumeBoundedSingleBytes() {
        val data = ByteArrayInputStream("abc".toByteArray())
        val input = object : InputStream() {
            override fun read(): Int = data.read()
            override fun read(bytes: ByteArray, offset: Int, length: Int): Int = 0
        }
        assertEquals("abc", AndroidScriptTransfer.readUtf8(input, maxBytes = 3))
    }

    @Test
    fun outputLimitUsesEncodedBytesRatherThanCharacterCount() {
        val output = ByteArrayOutputStream()
        assertThrows(IllegalArgumentException::class.java) {
            AndroidScriptTransfer.writeUtf8(output, "中文", maxBytes = 5)
        }
        assertEquals(0, output.size())
    }
}
