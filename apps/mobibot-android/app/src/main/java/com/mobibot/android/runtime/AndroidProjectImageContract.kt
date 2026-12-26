package com.mobibot.android.runtime

/** Share import/preview metadata and sampled decode bounds without allocating Android bitmaps. */
internal object AndroidProjectImageContract {
    private const val MAX_VISION_PIXELS = 16_777_216L
    private const val MAX_LEGACY_PREVIEW_PIXELS = 40_000_000L
    private const val MAX_SIDE = 8192
    private const val MAX_PREVIEW_SIDE = 1200

    data class Bounds(val width: Int, val height: Int, val sampleSize: Int) {
        fun requireDecoded(decodedWidth: Int, decodedHeight: Int) {
            fun matches(original: Int, actual: Int): Boolean {
                val floor = maxOf(1, original / sampleSize)
                val ceil = maxOf(1, (original + sampleSize - 1) / sampleSize)
                return actual in floor..ceil && actual <= MAX_PREVIEW_SIDE
            }
            require(matches(width, decodedWidth) && matches(height, decodedHeight)) {
                "图片实际采样解码尺寸与图片头不一致"
            }
        }
    }

    fun validate(
        width: Int, height: Int, mime: String?, extension: String, forNewImport: Boolean,
    ): Bounds {
        val pixelLimit = if (forNewImport) MAX_VISION_PIXELS else MAX_LEGACY_PREVIEW_PIXELS
        require(width in 1..MAX_SIDE && height in 1..MAX_SIDE &&
            width.toLong() * height.toLong() <= pixelLimit) {
            if (forNewImport) "图片超过视觉处理像素上限（16777216）或尺寸无效"
            else "图片尺寸无效或超过旧资源预览上限"
        }
        val accepted = when (extension.lowercase()) {
            ".png" -> setOf("image/png")
            ".jpg", ".jpeg" -> setOf("image/jpeg")
            ".bmp" -> setOf("image/bmp", "image/x-ms-bmp")
            ".webp" -> setOf("image/webp")
            else -> emptySet()
        }
        require(mime?.lowercase() in accepted) {
            "图片内容与文件扩展名不匹配，或图片格式无法识别"
        }
        var sample = 1
        // Ceil to keep odd dimensions within the budget for every supported decoder.
        while ((width + sample - 1) / sample > MAX_PREVIEW_SIDE ||
            (height + sample - 1) / sample > MAX_PREVIEW_SIDE) sample *= 2
        return Bounds(width, height, sample)
    }
}
