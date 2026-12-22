package com.mobibot.android.vision

import android.graphics.BitmapFactory
import android.graphics.Color
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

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
    ): String {
        require(red in 0..255 && green in 0..255 && blue in 0..255) {
            "RGB 通道必须在 0 到 255 之间"
        }
        require(tolerance in 0..255) { "颜色容差必须在 0 到 255 之间" }
        require(maxResults in 1..5000) { "最大结果数必须在 1 到 5000 之间" }
        require(
            png.size >= 24 && png.copyOfRange(0, 8).contentEquals(
                byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
            ),
        ) { "找色输入必须是有效 PNG 图片" }
        val bitmap = BitmapFactory.decodeByteArray(png, 0, png.size)
            ?: throw IllegalArgumentException("无法解码找色截图")
        try {
            val width = bitmap.width
            val height = bitmap.height
            val (left, top, searchWidth, searchHeight) =
                resolveRegion(width, height, regionX, regionY, regionWidth, regionHeight)
            val pixels = IntArray(width * height)
            bitmap.getPixels(pixels, 0, width, 0, 0, width, height)
            val matches = JSONArray()
            var count = 0
            for (y in top until top + searchHeight) {
                for (x in left until left + searchWidth) {
                    val pixel = pixels[y * width + x]
                    val actualRed = Color.red(pixel)
                    val actualGreen = Color.green(pixel)
                    val actualBlue = Color.blue(pixel)
                    if (
                        kotlin.math.abs(actualRed - red) <= tolerance &&
                        kotlin.math.abs(actualGreen - green) <= tolerance &&
                        kotlin.math.abs(actualBlue - blue) <= tolerance
                    ) {
                        matches.put(
                            JSONObject()
                                .put("x", x)
                                .put("y", y)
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
        } finally {
            bitmap.recycle()
        }
    }
    /**
     * Coarse sampled template matching for Android devices without OpenCV.
     * A candidate is accepted when the requested fraction of sampled RGB pixels
     * is within the per-channel tolerance. Returned boxes use screenshot pixels.
     */
    fun findImage(
        screenshotPng: ByteArray,
        templatePng: ByteArray,
        threshold: Double,
        maxResults: Int,
        regionX: Int = -1,
        regionY: Int = -1,
        regionWidth: Int = -1,
        regionHeight: Int = -1,
    ): String {
        require(threshold.isFinite() && threshold in 0.0..1.0) {
            "模板相似度阈值必须在 0 到 1 之间"
        }
        require(maxResults in 1..10) { "找图结果数量必须在 1 到 10 之间" }
        fun decode(bytes: ByteArray, label: String) =
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                ?: throw IllegalArgumentException("无法解码" + label)
        require(screenshotPng.size >= 24 && screenshotPng.copyOfRange(0, 8).contentEquals(
            byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
        )) { "找图截图必须是有效 PNG" }
        require(templatePng.size >= 24 && templatePng.copyOfRange(0, 8).contentEquals(
            byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
        )) { "找图模板必须是有效 PNG" }
        val source = decode(screenshotPng, "找图截图")
        val template = decode(templatePng, "找图模板")
        try {
            val sw = source.width
            val sh = source.height
            val tw = template.width
            val th = template.height
            val (left, top, searchWidth, searchHeight) =
                resolveRegion(sw, sh, regionX, regionY, regionWidth, regionHeight)
            require(tw <= searchWidth && th <= searchHeight) { "模板图片尺寸不能大于指定搜索区域" }
            val sourcePixels = IntArray(sw * sh)
            val templatePixels = IntArray(tw * th)
            source.getPixels(sourcePixels, 0, sw, 0, 0, sw, sh)
            template.getPixels(templatePixels, 0, tw, 0, 0, tw, th)

            val sampleX = (0 until minOf(12, tw)).map { i ->
                if (minOf(12, tw) == 1) 0 else i * (tw - 1) / (minOf(12, tw) - 1)
            }
            val sampleY = (0 until minOf(12, th)).map { i ->
                if (minOf(12, th) == 1) 0 else i * (th - 1) / (minOf(12, th) - 1)
            }
            val samples = ArrayList<Pair<Int, Int>>()
            for (y in sampleY) for (x in sampleX) samples.add(x to y)
            val distinct = samples.map { templatePixels[it.second * tw + it.first] }.distinct()
            require(distinct.size > 1) { "模板图片纹理信息不足，无法可靠匹配" }

            data class Match(val x: Int, val y: Int, val score: Double)
            val best = ArrayList<Match>()
            val pixelTolerance = 36
            val stride = 2
            for (y in top..(top + searchHeight - th) step stride) {
                for (x in left..(left + searchWidth - tw) step stride) {
                    var matched = 0
                    for ((sx, sy) in samples) {
                        val a = sourcePixels[(y + sy) * sw + x + sx]
                        val b = templatePixels[sy * tw + sx]
                        if (
                            kotlin.math.abs(Color.red(a) - Color.red(b)) <= pixelTolerance &&
                            kotlin.math.abs(Color.green(a) - Color.green(b)) <= pixelTolerance &&
                            kotlin.math.abs(Color.blue(a) - Color.blue(b)) <= pixelTolerance
                        ) matched++
                    }
                    val score = matched.toDouble() / samples.size
                    if (score < threshold) continue
                    val overlapIndex = best.indexOfFirst {
                        kotlin.math.abs(it.x - x) < maxOf(1, tw / 2) &&
                            kotlin.math.abs(it.y - y) < maxOf(1, th / 2)
                    }
                    val candidate = Match(x, y, score)
                    if (overlapIndex >= 0) {
                        if (score > best[overlapIndex].score) best[overlapIndex] = candidate
                    } else {
                        best.add(candidate)
                    }
                    best.sortByDescending { it.score }
                    while (best.size > maxResults) best.removeAt(best.lastIndex)
                }
            }
            val matches = JSONArray()
            best.forEach {
                matches.put(
                    JSONObject()
                        .put("x", it.x)
                        .put("y", it.y)
                        .put("width", tw)
                        .put("height", th)
                        .put("score", it.score),
                )
            }
            return JSONObject()
                .put("status", "completed")
                .put("width", sw)
                .put("height", sh)
                .put("count", best.size)
                .put("image_sha256", sha256(screenshotPng))
                .put("matches", matches)
                .toString()
        } finally {
            source.recycle()
            template.recycle()
        }
    }
    fun sha256(png: ByteArray): String =
        MessageDigest.getInstance("SHA-256")
            .digest(png)
            .joinToString("") { "%02x".format(it) }

    private fun resolveRegion(
        imageWidth: Int,
        imageHeight: Int,
        x: Int,
        y: Int,
        width: Int,
        height: Int,
    ): IntArray {
        if (x == -1 && y == -1 && width == -1 && height == -1) {
            return intArrayOf(0, 0, imageWidth, imageHeight)
        }
        require(x >= 0 && y >= 0 && width > 0 && height > 0) {
            "搜索区域必须是有效的 x、y、width、height"
        }
        require(x <= imageWidth && y <= imageHeight &&
            width <= imageWidth - x && height <= imageHeight - y) {
            "搜索区域超出屏幕范围"
        }
        return intArrayOf(x, y, width, height)
    }
}
