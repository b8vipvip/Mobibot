package com.mobibot.android.vision

import android.os.SystemClock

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
internal class AndroidVisionTaskGate {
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

/** One process-wide gate shared by OCR, color search, and template matching. */
internal object AndroidVisionTaskGateOwner {
    val gate = AndroidVisionTaskGate()
}

/** Serialize synchronous native vision calls with any outstanding asynchronous OCR task. */
internal fun <T> withAndroidVisionTask(block: () -> T): T {
    val lease = AndroidVisionTaskGateOwner.gate.tryAcquire()
        ?: throw IllegalStateException("已有原生视觉任务尚未结束，请稍后再试")
    return try {
        block()
    } finally {
        lease.close()
    }
}

/**
 * On-device OCR using the bundled ML Kit Chinese model (Chinese + Latin text).
 * All processing stays on the device; the caller must invoke this off the UI thread.
 */
object AndroidTextRecognition {
    private val gate = AndroidVisionTaskGateOwner.gate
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
        validateRequest(language, maxResults)
        val lease = acquireVisionLease()
        val capturedAt = SystemClock.elapsedRealtimeNanos() / 1_000_000_000.0
        return recognizeWithLease(png, language, maxResults, regionX, regionY, regionWidth, regionHeight, lease, capturedAt)
    }

    /** Acquire the native vision lease before capturing, so a stale OCR task blocks new screenshots too. */
    internal fun recognizeCaptured(
        capture: () -> ByteArray,
        language: String,
        maxResults: Int,
        regionX: Int = -1,
        regionY: Int = -1,
        regionWidth: Int = -1,
        regionHeight: Int = -1,
    ): String {
        validateRequest(language, maxResults)
        val lease = acquireVisionLease()
        val png = try {
            capture()
        } catch (error: Throwable) {
            lease.close()
            throw error
        }
        val capturedAt = SystemClock.elapsedRealtimeNanos() / 1_000_000_000.0
        return recognizeWithLease(png, language, maxResults, regionX, regionY, regionWidth, regionHeight, lease, capturedAt)
    }

    private fun validateRequest(language: String, maxResults: Int) {
        require(language in setOf("zh", "zh-CN", "chi_sim", "chi_sim+eng", "eng")) {
            "Android 内置 OCR 当前支持中文和拉丁文字，language 请使用 zh 或 eng"
        }
        require(maxResults in 1..500) { "OCR 最大结果数必须在 1 到 500 之间" }
    }

    private fun acquireVisionLease(): AndroidVisionTaskGate.Lease =
        gate.tryAcquire() ?: throw IllegalStateException("上一次原生视觉任务尚未结束，请稍后再试")

    private fun recognizeWithLease(
        png: ByteArray,
        language: String,
        maxResults: Int,
        regionX: Int,
        regionY: Int,
        regionWidth: Int,
        regionHeight: Int,
        lease: AndroidVisionTaskGate.Lease,
        capturedAt: Double,
    ): String {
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
            require(
                png.size >= 24 && png.copyOfRange(0, 8).contentEquals(
                    byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
                ),
            ) { "OCR 输入必须是有效 PNG 图片" }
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
            var textBytes = 0
            var truncated = false
            outer@ for (block in result.textBlocks) {
                for (line in block.lines) {
                    if (line.text.isBlank()) continue
                    if (count >= maxResults) {
                        truncated = true
                        break@outer
                    }
                    // Do not silently lose a possible duplicate target or guess a
                    // center by clipping a nonblank line with invalid coordinates.
                    textBytes = AndroidVisionResultBudget.addOcrText(line.text, textBytes)
                    val bounds = line.boundingBox
                        ?: throw IllegalArgumentException("OCR 非空文字缺少定位坐标")
                    val box = requireLocalLineBounds(
                        bounds.left, bounds.top, bounds.right, bounds.bottom, width, height,
                    )
                    items.put(
                        JSONObject()
                            .put("text", line.text)
                            .put("x", box[0] + left)
                            .put("y", box[1] + top)
                            .put("width", box[2])
                            .put("height", box[3]),
                    )
                    count++
                }
            }
            return JSONObject()
                .put("status", "recognized")
                .put("language", language)
                .put("width", imageWidth)
                .put("height", imageHeight)
                .put("count", count)
                .put("truncated", truncated)
                .put("captured_at", capturedAt)
                .put(
                    "image_sha256",
                    MessageDigest.getInstance("SHA-256")
                        .digest(png)
                        .joinToString("") { "%02x".format(it) },
                )
                .put("items", items)
                .toString()
                .let(AndroidVisionResultBudget::requireResultWithinBudget)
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

    internal fun requireLocalLineBounds(
        left: Int, top: Int, right: Int, bottom: Int,
        imageWidth: Int, imageHeight: Int,
    ): IntArray {
        require(
            imageWidth > 0 && imageHeight > 0 &&
                left >= 0 && top >= 0 && right > left && bottom > top &&
                right <= imageWidth && bottom <= imageHeight,
        ) { "OCR 非空文字定位框超出实际采样区域" }
        return intArrayOf(left, top, right - left, bottom - top)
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
