package com.mobibot.android.vision

import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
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

/** One exact lease survives caller timeout until native asynchronous completion. */
internal class AndroidOcrTaskGate {
    private val active = AtomicReference<Any?>(null)

    class Lease internal constructor(private val release: () -> Boolean) {
        fun close(): Boolean = release()
    }

    fun tryAcquire(): Lease? {
        val token = Any()
        if (!active.compareAndSet(null, token)) return null
        return Lease { active.compareAndSet(token, null) }
    }
}

/**
 * On-device OCR using the bundled ML Kit Chinese model (Chinese + Latin text).
 * All processing stays on the device; the caller must invoke this off the UI thread.
 */
object AndroidTextRecognition {
    private val gate = AndroidOcrTaskGate()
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

        val lease = gate.tryAcquire()
            ?: throw IllegalStateException("上一次原生 OCR 尚未结束，请稍后再试")
        var original: android.graphics.Bitmap? = null
        var cropped: android.graphics.Bitmap? = null
        var processing: com.google.android.gms.tasks.Task<*>? = null
        var releaseDeferred = false
        val cleaned = AtomicBoolean(false)
        fun releaseImages() {
            if (!cleaned.compareAndSet(false, true)) return
            try {
                if (cropped !== original) runCatching { cropped?.recycle() }
                runCatching { original?.recycle() }
            } finally {
                lease.close()
            }
        }
        try {
            val bitmap = decodeVisionBitmap(png, "OCR 输入图片").also { original = it }
            // The completion listener may recycle the image before await()
            // returns; retain dimensions before native ownership transfers.
            val imageWidth = bitmap.width
            val imageHeight = bitmap.height
            val (left, top, width, height) = resolveRegion(
                imageWidth, imageHeight, regionX, regionY, regionWidth, regionHeight
            )
            val inputBitmap = if (left == 0 && top == 0 &&
                width == imageWidth && height == imageHeight
            ) {
                bitmap
            } else {
                android.graphics.Bitmap.createBitmap(bitmap, left, top, width, height)
                    .also { cropped = it }
            }
            val processingTask = recognizer.process(InputImage.fromBitmap(inputBitmap, 0))
            processing = processingTask
            releaseAfterTaskCompletion(processingTask, ::releaseImages)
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
                .put("width", imageWidth)
                .put("height", imageHeight)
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
                val pending = processing
                if (pending == null || pending.isComplete) {
                    releaseImages()
                } else {
                    // Listener registration failure must not recycle an input
                    // still owned by ML Kit; preserve the gate until completion.
                    releaseAfterTaskCompletion(pending, ::releaseImages)
                }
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
