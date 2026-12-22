package com.mobibot.android.vision

import android.graphics.BitmapFactory
import android.graphics.Color
import org.json.JSONArray
import org.json.JSONObject

/** Pixel-based screen color search. Coordinates are in original screenshot pixels. */
object AndroidScreenVision {
    fun findColor(
        png: ByteArray,
        red: Int,
        green: Int,
        blue: Int,
        tolerance: Int,
        maxResults: Int,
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
            val pixels = IntArray(width * height)
            bitmap.getPixels(pixels, 0, width, 0, 0, width, height)
            val matches = JSONArray()
            var count = 0
            for (y in 0 until height) {
                for (x in 0 until width) {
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
                .put("matches", matches)
                .toString()
        } finally {
            bitmap.recycle()
        }
    }
}
