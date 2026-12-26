package com.mobibot.android.vision

/** Static project-template input, without converting or rewriting the original asset. */
internal enum class AndroidVisionTemplateFormat(val mimeTypes: Set<String>) {
    PNG(setOf("image/png")),
    JPEG(setOf("image/jpeg")),
    BMP(setOf("image/bmp", "image/x-ms-bmp")),
    WEBP(setOf("image/webp"));

    companion object {
        private const val MAX_BYTES = 64 * 1024 * 1024
        private val pngMagic = byteArrayOf(
            0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a,
        )
        private val pngEnd = byteArrayOf(
            0, 0, 0, 0, 0x49, 0x45, 0x4e, 0x44,
            0xae.toByte(), 0x42, 0x60, 0x82.toByte(),
        )

        private fun has(bytes: ByteArray, offset: Int, value: ByteArray): Boolean =
            offset >= 0 && offset <= bytes.size - value.size &&
                value.indices.all { bytes[offset + it] == value[it] }

        private fun uint32(bytes: ByteArray, offset: Int): Long =
            (0..3).fold(0L) { acc, index ->
                acc or ((bytes[offset + index].toLong() and 0xffL) shl (8 * index))
            }

        private fun requireStaticPng(bytes: ByteArray) {
            var offset = 8
            var count = 0
            var seenIdat = false
            while (offset <= bytes.size - 12) {
                require(count < 65_536) { "模板 PNG chunk 数量超过限制" }
                count++
                val length = (0..3).fold(0L) { acc, index ->
                    (acc shl 8) or (bytes[offset + index].toLong() and 0xffL)
                }
                val end = offset.toLong() + length + 12L
                require(end <= bytes.size.toLong()) { "模板 PNG chunk 长度无效" }
                val kind = bytes.copyOfRange(offset + 4, offset + 8).toString(Charsets.US_ASCII)
                require(kind != "acTL" && kind != "fcTL" && kind != "fdAT") {
                    "找图模板必须是静态单帧 PNG"
                }
                if (offset == 8) require(kind == "IHDR" && length == 13L) { "模板 PNG IHDR 无效" }
                if (kind == "IDAT") seenIdat = true
                if (kind == "IEND") {
                    require(length == 0L && end == bytes.size.toLong() && seenIdat) {
                        "模板 PNG IEND 或 IDAT 无效"
                    }
                    return
                }
                offset = end.toInt()
            }
            throw IllegalArgumentException("模板 PNG 图片容器不完整")
        }

        /**
         * Check bounded container identity before native decode. PNG also receives
         * the complete container/scanline check at the SDK boundary; non-PNG
         * actual decoding and dimensions remain the BitmapFactory responsibility.
         */
        fun detect(bytes: ByteArray): AndroidVisionTemplateFormat {
            require(bytes.isNotEmpty() && bytes.size <= MAX_BYTES) { "模板图片为空或超过 64 MiB" }
            if (has(bytes, 0, pngMagic)) {
                require(bytes.size >= 45 && has(bytes, 12, "IHDR".toByteArray()) &&
                    has(bytes, bytes.size - pngEnd.size, pngEnd)) { "模板 PNG 图片容器不完整" }
                requireStaticPng(bytes)
                return PNG
            }
            if (bytes.size >= 3 && has(bytes, 0, byteArrayOf(0xff.toByte(), 0xd8.toByte(), 0xff.toByte()))) {
                require(bytes.size >= 4 && has(bytes, bytes.size - 2, byteArrayOf(0xff.toByte(), 0xd9.toByte()))) {
                    "模板 JPEG 图片容器不完整"
                }
                return JPEG
            }
            if (has(bytes, 0, "BM".toByteArray())) {
                require(bytes.size >= 26 && uint32(bytes, 2) == bytes.size.toLong()) {
                    "模板 BMP 图片文件长度无效"
                }
                val dibLength = uint32(bytes, 14)
                val pixelOffset = uint32(bytes, 10)
                require(dibLength >= 12L && 14L + dibLength <= pixelOffset &&
                    pixelOffset < bytes.size.toLong()) { "模板 BMP 图片头或像素偏移无效" }
                return BMP
            }
            if (has(bytes, 0, "RIFF".toByteArray())) {
                require(bytes.size >= 20 && has(bytes, 8, "WEBP".toByteArray()) &&
                    uint32(bytes, 4) + 8L == bytes.size.toLong()) { "模板 WebP 图片容器不完整" }
                val kind = bytes.copyOfRange(12, 16).toString(Charsets.US_ASCII)
                val chunkLength = uint32(bytes, 16)
                require(chunkLength > 0 && 20L + chunkLength + (chunkLength and 1L) <= bytes.size.toLong()) {
                    "模板 WebP 数据块长度无效"
                }
                require(kind in setOf("VP8 ", "VP8L", "VP8X")) { "模板 WebP 图片头无效" }
                if (kind == "VP8X") {
                    require(chunkLength == 10L && (bytes[20].toInt() and 0x02) == 0) {
                        "找图模板不支持动态 WebP 图片"
                    }
                }
                return WEBP
            }
            throw IllegalArgumentException("找图模板必须是 PNG、JPEG、BMP 或静态 WebP 图片")
        }
    }
}
