package com.mobibot.android.vision

import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.security.MessageDigest

/**
 * Run resource cleanup only after an asynchronous ML Kit task has stopped
 * reading its InputImage. A direct executor keeps cleanup deterministic.
 */
internal fun releaseAfterTaskCompletion(
    task: com.google.android.gms.tasks.Task<*>,
    release: () -> Unit,
) {
    task.addOnCompleteListener(java.util.concurrent.Executor { command -> command.run() }) {
        release()
    }
}

/**
 * On-device OCR using the bundled ML Kit Chinese model (Chinese + Latin text).
 * All processing stays on the device; the caller must invoke this off the UI thread.
 */
object AndroidTextRecognition {
    private val recognizer by lazy {
        TextRecognition.getClient(ChineseTextRecognizerOptions.Builder().build())
    }

    fun recognize(
        png: ByteArray,
        language: String,
        maxResults: Int,
        regionX: Int = -1,
        regionY: Int = -1,
        regionWidth: Int = -1,
        regionHeight: Int = -1,
    ): String {
        require(language in setOf("zh", "zh-CN", "chi_sim", "chi_sim+eng", "eng")) {
            "Android 内置 OCR 当前支持中文和拉丁文字，language 请使用 zh 或 eng"
        }
        require(maxResults in 1..500) { "OCR 最大结果数必须在 1 到 500 之间" }
        require(
            png.size >= 24 && png.copyOfRange(0, 8).contentEquals(
                byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
            ),
        ) { "OCR 输入必须是有效 PNG 图片" }

        val bitmap = decodeVisionBitmap(png, "OCR 输入图片")
        var cropped: android.graphics.Bitmap? = null
        var releaseDeferred = false
        try {
            val (left, top, width, height) = resolveRegion(
                bitmap.width, bitmap.height, regionX, regionY, regionWidth, regionHeight
            )
            val inputBitmap = if (left == 0 && top == 0 &&
                width == bitmap.width && height == bitmap.height
            ) {
                bitmap
            } else {
                android.graphics.Bitmap.createBitmap(bitmap, left, top, width, height)
                    .also { cropped = it }
            }
            val processingTask = recognizer.process(InputImage.fromBitmap(inputBitmap, 0))
            releaseAfterTaskCompletion(processingTask) {
                cropped?.recycle()
                bitmap.recycle()
            }
            releaseDeferred = true
            val result = Tasks.await(processingTask, 15, TimeUnit.SECONDS)
            val items = JSONArray()
            var count = 0
            for (block in result.textBlocks) {
                for (line in block.lines) {
                    if (count >= maxResults) break
                    val bounds = line.boundingBox ?: continue
                    items.put(
                        JSONObject()
                            .put("text", line.text)
                            .put("x", bounds.left + left)
                            .put("y", bounds.top + top)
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
            if (!releaseDeferred) {
                cropped?.recycle()
                bitmap.recycle()
            }
        }
    }

    internal fun resolveRegion(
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
            "OCR 搜索区域必须是有效的 x、y、width、height"
        }
        require(
            x <= imageWidth && y <= imageHeight &&
                width <= imageWidth - x && height <= imageHeight - y
        ) { "OCR 搜索区域超出截图范围" }
        return intArrayOf(x, y, width, height)
    }
}
