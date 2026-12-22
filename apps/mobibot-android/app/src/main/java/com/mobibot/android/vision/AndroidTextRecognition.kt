package com.mobibot.android.vision

import android.graphics.BitmapFactory
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.security.MessageDigest

/**
 * On-device OCR using the bundled ML Kit Chinese model (Chinese + Latin text).
 * All processing stays on the device; the caller must invoke this off the UI thread.
 */
object AndroidTextRecognition {
    private val recognizer by lazy {
        TextRecognition.getClient(ChineseTextRecognizerOptions.Builder().build())
    }

    fun recognize(png: ByteArray, language: String, maxResults: Int): String {
        require(language in setOf("zh", "zh-CN", "chi_sim", "chi_sim+eng", "eng")) {
            "Android 内置 OCR 当前支持中文和拉丁文字，language 请使用 zh 或 eng"
        }
        require(maxResults in 1..500) { "OCR 最大结果数必须在 1 到 500 之间" }
        require(
            png.size >= 24 && png.copyOfRange(0, 8).contentEquals(
                byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
            ),
        ) { "OCR 输入必须是有效 PNG 图片" }

        val bitmap = BitmapFactory.decodeByteArray(png, 0, png.size)
            ?: throw IllegalArgumentException("无法解码 OCR 输入图片")
        try {
            val result = Tasks.await(
                recognizer.process(InputImage.fromBitmap(bitmap, 0)),
                15,
                TimeUnit.SECONDS,
            )
            val items = JSONArray()
            var count = 0
            for (block in result.textBlocks) {
                for (line in block.lines) {
                    if (count >= maxResults) break
                    val bounds = line.boundingBox ?: continue
                    items.put(
                        JSONObject()
                            .put("text", line.text)
                            .put("x", bounds.left)
                            .put("y", bounds.top)
                            .put("width", bounds.width())
                            .put("height", bounds.height()),
                    )
                    count++
                }
                if (count >= maxResults) break
            }
            return JSONObject()
                .put("status", "recognized")
                .put("language", language)
                .put("width", bitmap.width)
                .put("height", bitmap.height)
                .put("count", count)
                .put(
                    "image_sha256",
                    MessageDigest.getInstance("SHA-256")
                        .digest(png)
                        .joinToString("") { "%02x".format(it) },
                )
                .put("items", items)
                .toString()
        } finally {
            bitmap.recycle()
        }
    }
}
