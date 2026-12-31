package com.mobibot.android.vision

import android.graphics.BitmapFactory
import android.graphics.Color
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

/**
 * Validated screenshot subregion. Pixel storage is proportional to the
 * requested area, while coordinates exposed to callers remain screen-relative.
 */
internal data class AndroidVisionRegion(
    val left: Int,
    val top: Int,
    val width: Int,
    val height: Int,
) {
    val pixelCount: Int get() = width * height

    fun screenX(localX: Int): Int {
        require(localX in 0 until width) { "区域内 X 坐标越界" }
        return left + localX
    }

    fun screenY(localY: Int): Int {
        require(localY in 0 until height) { "区域内 Y 坐标越界" }
        return top + localY
    }
}

internal fun resolveAndroidVisionRegion(
    imageWidth: Int, imageHeight: Int,
    x: Int, y: Int, width: Int, height: Int,
): AndroidVisionRegion {
    validateAndroidVisionImageDimensions(imageWidth, imageHeight)
    if (x == -1 && y == -1 && width == -1 && height == -1) {
        return AndroidVisionRegion(0, 0, imageWidth, imageHeight)
    }
    require(x >= 0 && y >= 0 && width > 0 && height > 0) {
        "搜索区域必须是有效的 x、y、width、height"
    }
    require(x <= imageWidth && y <= imageHeight &&
        width <= imageWidth - x && height <= imageHeight - y) {
        "搜索区域超出屏幕范围"
    }
    return AndroidVisionRegion(x, y, width, height)
}



/**
 * Bound bitmap allocations before decoding untrusted screenshots or project templates.
 * 16 Mi pixels keeps the pixel buffer below 64 MiB for ARGB_8888.
 */
internal fun validateAndroidVisionImageDimensions(width: Int, height: Int) {
    require(width > 0 && height > 0) { "图片尺寸无效" }
    require(width.toLong() * height.toLong() <= 16_777_216L) {
        "图片超过视觉处理像素上限（16777216），请先缩小图片"
    }
}

internal fun validateDecodedVisionDimensions(
    declaredWidth: Int, declaredHeight: Int, decodedWidth: Int, decodedHeight: Int,
) {
    validateAndroidVisionImageDimensions(decodedWidth, decodedHeight)
    require(declaredWidth == decodedWidth && declaredHeight == decodedHeight) {
        "图片实际解码尺寸与图片头不一致"
    }
}

internal fun decodeVisionBitmap(
    bytes: ByteArray, label: String, acceptedMimeTypes: Set<String> = setOf("image/png"),
): android.graphics.Bitmap {
    require(bytes.isNotEmpty() && bytes.size <= 64 * 1024 * 1024) {
        "图片数据为空或超过 64 MiB"
    }
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
    require(bounds.outMimeType?.lowercase() in acceptedMimeTypes) {
        "$label 图片头格式与实际解码格式不一致"
    }
    validateAndroidVisionImageDimensions(bounds.outWidth, bounds.outHeight)
    val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        ?: throw IllegalArgumentException("无法解码" + label)
    try {
        validateDecodedVisionDimensions(bounds.outWidth, bounds.outHeight, bitmap.width, bitmap.height)
        return bitmap
    } catch (error: Throwable) {
        bitmap.recycle()
        throw error
    }
}

/** Acquire independently; the first allocation must be closed even if the second fails. */
internal inline fun <T, R> withVisionPair(
    first: () -> T, second: () -> T, release: (T) -> Unit, work: (T, T) -> R,
): R {
    val source = first()
    try {
        val template = second()
        try {
            return work(source, template)
        } finally {
            release(template)
        }
    } finally {
        release(source)
    }
}

/** Pixel-based screen color search. Coordinates are in original screenshot pixels. */
object AndroidScreenVision {
    fun findColor(
        png: ByteArray,
        red: Int,
        green: Int,
        blue: Int,
        tolerance: Int,
        maxResults: Int,
        regionX: Int = -1,
        regionY: Int = -1,
        regionWidth: Int = -1,
        regionHeight: Int = -1,
        mode: String = "channel",
    ): String = withAndroidVisionTask {
        findColorUnlocked(
            png, red, green, blue, tolerance, maxResults,
            regionX, regionY, regionWidth, regionHeight, mode,
        )
    }

    /** Acquire the shared vision gate before the capture service allocates a new frame. */
    internal fun findColorCaptured(
        capture: () -> ByteArray,
        red: Int,
        green: Int,
        blue: Int,
        tolerance: Int,
        maxResults: Int,
        regionX: Int,
        regionY: Int,
        regionWidth: Int,
        regionHeight: Int,
        mode: String,
    ): String = withAndroidVisionTask {
        findColorUnlocked(
            capture(), red, green, blue, tolerance, maxResults,
            regionX, regionY, regionWidth, regionHeight, mode,
        )
    }

    private fun findColorUnlocked(
        png: ByteArray,
        red: Int,
        green: Int,
        blue: Int,
        tolerance: Int,
        maxResults: Int,
        regionX: Int = -1,
        regionY: Int = -1,
        regionWidth: Int = -1,
        regionHeight: Int = -1,
        mode: String = "channel",
    ): String {
        require(mode == "channel" || mode == "euclidean") { "找色模式必须是 channel 或 euclidean" }
        val maxTolerance = if (mode == "channel") 255 else 442
        require(red in 0..255 && green in 0..255 && blue in 0..255) {
            "RGB 通道必须在 0 到 255 之间"
        }
        require(tolerance in 0..maxTolerance) {
            "当前找色模式的颜色容差必须在 0 到 $maxTolerance 之间"
        }
        require(maxResults in 1..5000) { "最大结果数必须在 1 到 5000 之间" }
        require(
            png.size >= 24 && png.copyOfRange(0, 8).contentEquals(
                byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
            ),
        ) { "找色输入必须是有效 PNG 图片" }
        val bitmap = decodeVisionBitmap(png, "找色截图")
        try {
            val width = bitmap.width
            val height = bitmap.height
            val region = resolveAndroidVisionRegion(
                width, height, regionX, regionY, regionWidth, regionHeight,
            )
            // Allocate only the requested region; a small-area search no longer
            // duplicates the entire 16 Mi-pixel screenshot into another IntArray.
            val pixels = IntArray(region.pixelCount)
            bitmap.getPixels(
                pixels, 0, region.width, region.left, region.top, region.width, region.height,
            )
            val matches = JSONArray()
            var count = 0
            for (y in 0 until region.height) {
                for (x in 0 until region.width) {
                    val pixel = pixels[y * region.width + x]
                    val actualRed = Color.red(pixel)
                    val actualGreen = Color.green(pixel)
                    val actualBlue = Color.blue(pixel)
                    val matched = if (mode == "channel") {
                        kotlin.math.abs(actualRed - red) <= tolerance &&
                            kotlin.math.abs(actualGreen - green) <= tolerance &&
                            kotlin.math.abs(actualBlue - blue) <= tolerance
                    } else {
                        val redDelta = actualRed - red
                        val greenDelta = actualGreen - green
                        val blueDelta = actualBlue - blue
                        redDelta * redDelta + greenDelta * greenDelta +
                            blueDelta * blueDelta <= tolerance * tolerance
                    }
                    if (matched) {
                        matches.put(
                            JSONObject()
                                .put("x", region.screenX(x))
                                .put("y", region.screenY(y))
                                .put("r", actualRed)
                                .put("g", actualGreen)
                                .put("b", actualBlue),
                        )
                        count++
                        if (count >= maxResults) break
                    }
                }
                if (count >= maxResults) break
            }
            return JSONObject()
                .put("status", "completed")
                .put("width", width)
                .put("height", height)
                .put("count", count)
                .put("image_sha256", sha256(png))
                .put("matches", matches)
                .toString()
                .let(AndroidVisionResultBudget::requireResultWithinBudget)
        } finally {
            bitmap.recycle()
        }
    }
    fun findImage(
        screenshotPng: ByteArray,
        templatePng: ByteArray,
        threshold: Double,
        maxResults: Int,
        regionX: Int = -1,
        regionY: Int = -1,
        regionWidth: Int = -1,
        regionHeight: Int = -1,
        scales: List<Double> = listOf(1.0),
    ): String = withAndroidVisionTask {
        findImageUnlocked(
            screenshotPng, templatePng, threshold, maxResults,
            regionX, regionY, regionWidth, regionHeight, scales,
        )
    }

    /** Acquire the shared vision gate before screen capture and template decoding. */
    internal fun findImageCaptured(
        capture: () -> ByteArray,
        templatePng: ByteArray,
        threshold: Double,
        maxResults: Int,
        regionX: Int,
        regionY: Int,
        regionWidth: Int,
        regionHeight: Int,
        scales: List<Double>,
    ): String = withAndroidVisionTask {
        findImageUnlocked(
            capture(), templatePng, threshold, maxResults,
            regionX, regionY, regionWidth, regionHeight, scales,
        )
    }

    /**
     * Bounded sampled-RGB template matching for Android devices without OpenCV.
     * A candidate is accepted when the requested fraction of sampled RGB pixels
     * is within the per-channel tolerance. Returned boxes use screenshot pixels.
     */
    private fun findImageUnlocked(
        screenshotPng: ByteArray,
        templatePng: ByteArray,
        threshold: Double,
        maxResults: Int,
        regionX: Int = -1,
        regionY: Int = -1,
        regionWidth: Int = -1,
        regionHeight: Int = -1,
        scales: List<Double> = listOf(1.0),
    ): String {
        require(threshold.isFinite() && threshold in 0.0..1.0) {
            "模板相似度阈值必须在 0 到 1 之间"
        }
        require(maxResults in 1..20) { "找图结果数量必须在 1 到 20 之间" }
        require(scales.isNotEmpty() && scales.size <= 15 &&
            scales.all { it.isFinite() && it in 0.25..4.0 }) {
            "多尺度参数必须是 1～15 个 0.25～4.0 之间的有限数值"
        }
        require(screenshotPng.size >= 24 && screenshotPng.copyOfRange(0, 8).contentEquals(
            byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
        )) { "找图截图必须是有效 PNG" }
        // Preserve raw template bytes (including JPG/BMP/WebP from project archives);
        // the decoder checks declared format and actual dimensions before use.
        val templateFormat = AndroidVisionTemplateFormat.detect(templatePng)
        return withVisionPair(
            { decodeVisionBitmap(screenshotPng, "找图截图") },
            { decodeVisionBitmap(templatePng, "找图模板", templateFormat.mimeTypes) },
            { it.recycle() },
        ) { source, template ->
            val sourceWidth = source.width
            val sourceHeight = source.height
            val originalTemplateWidth = template.width
            val originalTemplateHeight = template.height
            val region = resolveAndroidVisionRegion(
                sourceWidth, sourceHeight, regionX, regionY, regionWidth, regionHeight,
            )
            // Template scanning uses region-local pixels; result coordinates are
            // translated back to the original screenshot below.
            val sourcePixels = IntArray(region.pixelCount)
            source.getPixels(
                sourcePixels, 0, region.width, region.left, region.top, region.width, region.height,
            )

            data class Match(
                val x: Int,
                val y: Int,
                val width: Int,
                val height: Int,
                val score: Double,
            )

            fun overlapRatio(first: Match, second: Match): Double {
                val x1 = maxOf(first.x, second.x)
                val y1 = maxOf(first.y, second.y)
                val x2 = minOf(first.x + first.width, second.x + second.width)
                val y2 = minOf(first.y + first.height, second.y + second.height)
                val intersection = maxOf(0, x2 - x1) * maxOf(0, y2 - y1)
                if (intersection == 0) return 0.0
                val union = first.width * first.height + second.width * second.height - intersection
                return intersection.toDouble() / union
            }

            val best = ArrayList<Match>()
            var validScaleFound = false
            val pixelTolerance = 36
            val budget = AndroidTemplateSearchBudget()
            for (scale in scales.distinct()) {
                val scaledSize = resolveAndroidTemplateScale(
                    originalTemplateWidth, originalTemplateHeight, scale,
                    region.width, region.height,
                ) ?: continue
                val (scaledWidth, scaledHeight) = scaledSize
                // Bound the two pixel arrays before allocating the scaled template.
                // The source IntArray contains only the selected region, not the
                // full decoded screenshot. Budget the memory actually allocated.
                validateAndroidTemplateWorkingSet(
                    region.width, region.height, scaledWidth, scaledHeight,
                )
                validScaleFound = true
                val scaledTemplate = if (
                    scaledWidth == originalTemplateWidth &&
                    scaledHeight == originalTemplateHeight
                ) {
                    template
                } else {
                    android.graphics.Bitmap.createScaledBitmap(
                        template, scaledWidth, scaledHeight, true
                    )
                }
                try {
                    val templatePixels = IntArray(scaledWidth * scaledHeight)
                    scaledTemplate.getPixels(
                        templatePixels, 0, scaledWidth, 0, 0, scaledWidth, scaledHeight
                    )
                    scanAndroidTemplateSamples(
                        sourcePixels, region.width, region.height,
                        templatePixels, scaledWidth, scaledHeight,
                        0, 0, region.width, region.height,
                        threshold, pixelTolerance, budget,
                    ) { x, y, score ->
                        val candidate = Match(region.screenX(x), region.screenY(y), scaledWidth, scaledHeight, score)
                        val overlapIndex = best.indexOfFirst {
                            budget.charge()
                            overlapRatio(candidate, it) >= 0.20
                        }
                        if (overlapIndex < 0) {
                            best.add(candidate)
                        } else {
                            val existing = best[overlapIndex]
                            val candidateArea = candidate.width * candidate.height
                            val existingArea = existing.width * existing.height
                            if (
                                candidateArea > existingArea &&
                                candidate.score >= existing.score - 0.10
                            ) {
                                best[overlapIndex] = candidate
                            } else if (
                                candidateArea == existingArea &&
                                candidate.score > existing.score
                            ) {
                                best[overlapIndex] = candidate
                            } else if (candidate.score > existing.score + 0.10) {
                                best[overlapIndex] = candidate
                            }
                        }
                        val candidateLimit = maxResults * scales.size
                        if (best.size > candidateLimit) {
                            // Sorting a bounded candidate list also consumes work.
                            budget.charge(best.size.toLong() * 10L)
                            best.sortByDescending { it.score }
                            while (best.size > candidateLimit) best.removeAt(best.lastIndex)
                        }
                    }
                } finally {
                    if (scaledTemplate !== template) scaledTemplate.recycle()
                }
            }
            require(validScaleFound) { "没有可用的模板缩放尺寸，请调整 scales 或搜索区域" }
            best.sortByDescending { it.score }
            while (best.size > maxResults) best.removeAt(best.lastIndex)
            val matches = JSONArray()
            best.forEach {
                matches.put(
                    JSONObject()
                        .put("x", it.x)
                        .put("y", it.y)
                        .put("width", it.width)
                        .put("height", it.height)
                        .put("score", it.score),
                )
            }
            JSONObject()
                .put("status", "completed")
                .put("width", sourceWidth)
                .put("height", sourceHeight)
                .put("count", best.size)
                .put("image_sha256", sha256(screenshotPng))
                .put("matches", matches)
                .toString()
                .let(AndroidVisionResultBudget::requireResultWithinBudget)
        }
    }

    fun sha256(png: ByteArray): String =
        MessageDigest.getInstance("SHA-256")
            .digest(png)
            .joinToString("") { "%02x".format(it) }


}
