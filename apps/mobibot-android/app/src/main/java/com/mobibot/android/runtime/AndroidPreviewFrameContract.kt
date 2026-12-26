package com.mobibot.android.runtime

/** UI-side boundary matching native 720px JPEG and Python 4 MiB preview limits. */
internal object AndroidPreviewFrameContract {
    private const val MAX_BYTES = 4 * 1024 * 1024
    private const val MAX_BASE64 = 4 * ((MAX_BYTES + 2) / 3)
    private const val MAX_DIMENSION = 720

    /** Validate a standard padded, no-wrap Base64 frame before decoding/allocation. */
    fun decodedLength(value: String): Int {
        require(value.isNotEmpty() && value.length <= MAX_BASE64 && value.length % 4 == 0) {
            "实时预览帧 Base64 大小无效"
        }
        val padding = when {
            value.endsWith("==") -> 2
            value.endsWith("=") -> 1
            else -> 0
        }
        for (index in 0 until value.length - padding) {
            val ch = value[index]
            require(ch in 'A'..'Z' || ch in 'a'..'z' || ch in '0'..'9' || ch == '+' || ch == '/') {
                "实时预览帧 Base64 格式无效"
            }
        }
        val bytes = value.length / 4 * 3 - padding
        require(bytes in 5..MAX_BYTES) { "实时预览帧超过大小限制或不完整" }
        return bytes
    }

    fun requireJpeg(bytes: ByteArray, expected: Int) {
        require(expected in 5..MAX_BYTES && bytes.size == expected &&
            (bytes[0].toInt() and 0xff) == 0xff && (bytes[1].toInt() and 0xff) == 0xd8 &&
            (bytes[bytes.lastIndex - 1].toInt() and 0xff) == 0xff &&
            (bytes.last().toInt() and 0xff) == 0xd9
        ) { "实时预览 JPEG 字节格式或大小无效" }
    }

    fun requireDimensions(width: Int, height: Int, mime: String?) {
        require(width in 1..MAX_DIMENSION && height in 1..MAX_DIMENSION && mime == "image/jpeg") {
            "实时预览 JPEG 尺寸或格式无效"
        }
    }
}
