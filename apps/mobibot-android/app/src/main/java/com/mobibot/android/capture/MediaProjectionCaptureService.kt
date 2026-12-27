package com.mobibot.android.capture

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.SystemClock
import android.util.DisplayMetrics
import android.view.WindowManager
import android.view.Display
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/**
 * Bound screen capture dimensions before allocating an ImageReader or Bitmap.
 * The limit matches Android vision decoding (16 Mi pixels).
 */
internal fun isSupportedCaptureTimeout(timeoutMs: Long): Boolean = timeoutMs in 1L..10_000L

internal fun isSupportedCaptureDimensions(width: Int, height: Int): Boolean =
    width > 0 && height > 0 && width.toLong() * height.toLong() <= 16_777_216L

/**
 * Ignore frames delivered by an old ImageReader after the default display has
 * rotated and the virtual display has been resized.
 */
internal fun isCurrentCaptureFrame(
    imageWidth: Int,
    imageHeight: Int,
    captureWidth: Int,
    captureHeight: Int,
): Boolean =
    imageWidth > 0 &&
        imageHeight > 0 &&
        imageWidth == captureWidth &&
        imageHeight == captureHeight

/**
 * Bound preview JPEG dimensions before encoding and Base64 transport.
 * Preserve aspect ratio and never upscale small device frames.
 */
internal fun previewFrameDimensions(
    width: Int,
    height: Int,
    maxDimension: Int = 720,
): Pair<Int, Int>? {
    if (width <= 0 || height <= 0 || maxDimension <= 0) return null
    val largest = maxOf(width, height)
    if (largest <= maxDimension) return width to height
    val scale = maxDimension.toDouble() / largest.toDouble()
    return maxOf(1, (width * scale).toInt()) to maxOf(1, (height * scale).toInt())
}

/**
 * ImageReader 的 RGBA_8888 plane 必须能完整复制到按行填充的 ARGB_8888 Bitmap。
 * 返回填充后的 bitmap 宽度；布局、步幅或缓冲区长度不匹配时拒绝该帧。
 */
internal fun capturePaddedBitmapWidth(
    imageWidth: Int,
    imageHeight: Int,
    pixelStride: Int,
    rowStride: Int,
    bufferRemaining: Int,
): Int? {
    if (imageWidth <= 0 || imageHeight <= 0 || pixelStride != 4 || rowStride <= 0) return null
    if (rowStride % pixelStride != 0) return null
    if (rowStride.toLong() < imageWidth.toLong() * pixelStride) return null
    // The last row need not expose trailing padding bytes (Image.Plane
    // getBuffer contract). Actual pixel bytes must still all be present.
    val requiredPixels = rowStride.toLong() * (imageHeight.toLong() - 1L) +
        imageWidth.toLong() * pixelStride.toLong()
    if (requiredPixels > bufferRemaining.toLong()) return null
    val paddedWidth = rowStride / pixelStride
    if (paddedWidth < imageWidth) return null
    if (paddedWidth.toLong() * imageHeight.toLong() > 16_777_216L) return null
    return paddedWidth
}

/** The Bitmap copy needs full padded rows, including the final padding.
 *  Never read missing bytes; synthesize only absent non-pixel tail padding.
 */
internal data class CaptureBitmapPixels(val paddedWidth: Int, val buffer: ByteBuffer)

internal fun prepareCaptureBitmapPixels(
    imageWidth: Int,
    imageHeight: Int,
    pixelStride: Int,
    rowStride: Int,
    source: ByteBuffer,
): CaptureBitmapPixels? {
    val paddedWidth = capturePaddedBitmapWidth(
        imageWidth, imageHeight, pixelStride, rowStride, source.remaining(),
    ) ?: return null
    val fullBytes = paddedWidth * imageHeight * pixelStride
    val view = source.duplicate()
    if (view.remaining() >= fullBytes) {
        view.limit(view.position() + fullBytes)
        return CaptureBitmapPixels(paddedWidth, view.slice())
    }
    // The validated minimum proves only the final padding is missing.
    // Allocate at most the existing Bitmap pixel budget; new bytes are zero.
    val complete = ByteBuffer.allocate(fullBytes)
    complete.put(view)
    complete.position(0)
    return CaptureBitmapPixels(paddedWidth, complete)
}

/** Exact service publication survives late stop callbacks from an old instance. */
internal class CaptureServiceOwner<T : Any> {
    private val current = AtomicReference<T?>(null)

    fun replace(owner: T) { current.set(owner) }
    fun get(): T? = current.get()
    fun clear(owner: T): Boolean = current.compareAndSet(owner, null)
}

/** Publish only after every required service bootstrap step has completed. */
internal fun <T : Any> bootstrapCaptureService(
    owner: CaptureServiceOwner<T>,
    service: T,
    startForeground: () -> Unit,
    startWorker: () -> Unit,
    rollback: () -> Unit,
) {
    try {
        startForeground()
        startWorker()
        owner.replace(service)
    } catch (error: Exception) {
        // Preserve the bootstrap failure; cleanup is best-effort and must not
        // replace the actionable cause that Android/Crash reporting observes.
        runCatching(rollback).exceptionOrNull()?.let(error::addSuppressed)
        throw error
    }
}

/**
 * Release every capture resource independently. A failed release is reported,
 * but neither it nor a failing reporter may prevent later resources from closing.
 */
internal fun runCaptureCleanup(
    actions: List<() -> Unit>,
    onFailure: (Exception) -> Unit,
) {
    actions.forEach { action ->
        try {
            action()
        } catch (error: Exception) {
            runCatching { onFailure(error) }
        }
    }
}

/** Only the explicit system-consent success result with payload is a usable grant. */
internal fun hasValidProjectionGrant(resultCode: Int, hasResultData: Boolean): Boolean =
    resultCode == -1 && hasResultData

internal fun throwCaptureWaitInterrupted(interrupted: InterruptedException): Nothing {
    Thread.currentThread().interrupt()
    throw IllegalStateException("等待屏幕帧被中断", interrupted)
}

/** One total wait budget covers contention and the subsequent frame request. */
internal class CaptureRequestGate(
    private val monotonicMs: () -> Long,
) {
    private val lock = ReentrantLock(true)

    fun <T> withDeadline(timeoutMs: Long, block: (Long) -> T): T {
        require(isSupportedCaptureTimeout(timeoutMs)) { "屏幕帧等待超时必须在 1 到 10000 毫秒之间" }
        val startedAt = monotonicMs()
        check(startedAt >= 0L) { "屏幕采集单调时钟无效" }
        // Saturate rather than wrap when a monotonic clock approaches Long.MAX_VALUE.
        val deadline = if (startedAt > Long.MAX_VALUE - timeoutMs) {
            Long.MAX_VALUE
        } else {
            startedAt + timeoutMs
        }
        val now = monotonicMs()
        check(now >= startedAt) { "屏幕采集单调时钟不能回退" }
        val remainingMs = deadline - now
        if (remainingMs <= 0L) {
            throw IllegalStateException("等待屏幕帧超时：采集器仍在处理上一请求")
        }
        val acquired = try {
            lock.tryLock(remainingMs, TimeUnit.MILLISECONDS)
        } catch (interrupted: InterruptedException) {
            throwCaptureWaitInterrupted(interrupted)
        }
        if (!acquired) {
            throw IllegalStateException("等待屏幕帧超时：采集器仍在处理上一请求")
        }
        try {
            val acquiredAt = monotonicMs()
            check(acquiredAt >= now) { "屏幕采集单调时钟不能回退" }
            check(acquiredAt < deadline) { "等待屏幕帧超时：采集器仍在处理上一请求" }
            return block(deadline)
        } finally {
            lock.unlock()
        }
    }
}

/**
 * 用户在系统投屏授权界面明确同意后启动的屏幕采集前台服务。
 * 仅在授权有效期间采集屏幕，停止服务即释放投影、虚拟显示和图像读取器。
 */
class MediaProjectionCaptureService : Service() {
    private var projection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null
    private var captureWidth = 0
    private var captureHeight = 0
    private var captureDensityDpi = 0
    private var displayListenerRegistered = false
    private var worker: HandlerThread? = null
    private var workerHandler: Handler? = null
    private val stopped = AtomicBoolean(false)
    private val ready = AtomicBoolean(false)
    private val lifecycleLock = Any()
    private val captureGate = CaptureRequestGate { SystemClock.elapsedRealtime() }
    private val frameLock = java.lang.Object()
    private val mailbox = CaptureFrameMailbox()

    private val displayListener = object : DisplayManager.DisplayListener {
        override fun onDisplayAdded(displayId: Int) = Unit
        override fun onDisplayRemoved(displayId: Int) = Unit

        override fun onDisplayChanged(displayId: Int) {
            if (displayId == Display.DEFAULT_DISPLAY) {
                workerHandler?.post { refreshDisplayMetrics() }
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        // Do not publish a discoverable service instance until foreground startup
        // and the capture worker are both ready. A failed bootstrap must not leave
        // a stale owner visible to Phone.screenshot()/isRunning().
        bootstrapCaptureService(
            instance,
            this,
            startForeground = { startForegroundCompat() },
            startWorker = {
                val captureWorker = HandlerThread("MobibotScreenCapture")
                captureWorker.start()
                worker = captureWorker
                workerHandler = Handler(captureWorker.looper)
            },
            rollback = {
                val captureWorker = worker
                worker = null
                workerHandler = null
                // Roll back each acquired resource independently. A worker
                // shutdown failure must not leave the foreground notification.
                runCaptureCleanup(
                    listOf(
                        {
                            captureWorker?.quitSafely()
                            Unit
                        },
                        { stopForeground(true) },
                    ),
                ) { error ->
                    android.util.Log.w("MobibotCapture", "回滚屏幕采集服务启动失败", error)
                }
            },
        )
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (isCaptureReady()) return START_NOT_STICKY
        if (intent == null) {
            stopSelf(startId)
            return START_NOT_STICKY
        }
        val resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, 0)
        val data = if (Build.VERSION.SDK_INT >= 33) {
            intent.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent.getParcelableExtra(EXTRA_RESULT_DATA)
        }
        if (data == null || !hasValidProjectionGrant(resultCode, true)) {
            stopSelf(startId)
            return START_NOT_STICKY
        }
        try {
            startProjection(resultCode, data)
        } catch (error: Exception) {
            android.util.Log.w("MobibotCapture", "屏幕采集启动失败，已释放资源", error)
            stopCapture()
            stopSelf(startId)
        }
        return START_NOT_STICKY
    }

    private fun startForegroundCompat() {
        val notification = buildNotification()
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun buildNotification(): Notification {
        val builder = if (Build.VERSION.SDK_INT >= 26) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder
            .setContentTitle("Mobibot 屏幕采集")
            .setContentText("屏幕采集已由用户授权并正在运行")
            .setSmallIcon(android.R.drawable.ic_menu_camera)
            .setOngoing(true)
            .build()
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val manager = getSystemService(NotificationManager::class.java)
            manager.createNotificationChannel(
                NotificationChannel(
                    CHANNEL_ID,
                    "Mobibot 屏幕采集",
                    NotificationManager.IMPORTANCE_LOW,
                ),
            )
        }
    }

    private fun startProjection(resultCode: Int, data: Intent): Unit = synchronized(lifecycleLock) {
        check(!stopped.get() && projection == null) { "屏幕采集已停止或已经启动" }
        val manager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val activeProjection = manager.getMediaProjection(resultCode, data)
            ?: throw IllegalStateException("系统未授予屏幕采集权限")
        projection = activeProjection
        activeProjection.registerCallback(
            object : MediaProjection.Callback() {
                override fun onStop() {
                    stopCapture()
                    stopSelf()
                }
            },
            workerHandler,
        )

        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        (getSystemService(WINDOW_SERVICE) as WindowManager).defaultDisplay.getRealMetrics(metrics)
        val width = metrics.widthPixels
        val height = metrics.heightPixels
        require(isSupportedCaptureDimensions(width, height)) {
            "屏幕尺寸无效或超过采集像素上限（16777216）"
        }

        captureWidth = width
        captureHeight = height
        captureDensityDpi = metrics.densityDpi
        val reader = createImageReader(width, height)
        imageReader = reader
        synchronized(frameLock) { mailbox.setSource(reader) }

        virtualDisplay = activeProjection.createVirtualDisplay(
            "MobibotScreenCapture",
            width,
            height,
            metrics.densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            reader.surface,
            null,
            workerHandler,
        ) ?: throw IllegalStateException("无法创建屏幕虚拟显示")
        (getSystemService(Context.DISPLAY_SERVICE) as DisplayManager)
            .registerDisplayListener(displayListener, workerHandler)
        displayListenerRegistered = true
        ready.set(true)
    }

    private fun isCaptureReady(): Boolean = ready.get() && !stopped.get()

    private fun createImageReader(width: Int, height: Int): ImageReader {
        val reader = ImageReader.newInstance(
            width,
            height,
            android.graphics.PixelFormat.RGBA_8888,
            2,
        )
        try {
            reader.setOnImageAvailableListener({ source ->
                try {
                    val request = synchronized(frameLock) {
                        if (stopped.get() || !mailbox.isCurrentSource(source)) return@setOnImageAvailableListener
                        mailbox.claim(source)
                    }
                    // Drain current-source frames even with no request. A queued event
                    // from a closed/rotated reader must never be used for a replacement.
                    val frame = source.acquireLatestImage() ?: return@setOnImageAvailableListener
                    val frameBytes = frame.use { image ->
                        if (request == null || !isCurrentCaptureFrame(
                            image.width,
                            image.height,
                            captureWidth,
                            captureHeight,
                        )) return@use null
                        if (request.format == FORMAT_JPEG) {
                            imageToJpeg(image, request.quality)
                        } else {
                            imageToPng(image)
                        }
                    } ?: return@setOnImageAvailableListener
                    // Do not publish a frame until its reader image was closed.
                    if (request == null) return@setOnImageAvailableListener
                    synchronized(frameLock) {
                        if (!stopped.get() && mailbox.complete(source, request, frameBytes)) {
                            frameLock.notifyAll()
                        }
                    }
                } catch (error: Exception) {
                    failCurrentReader(source, error)
                }
            }, workerHandler)
        } catch (error: Exception) {
            runCatching { reader.close() }
            throw error
        }
        return reader
    }

    /**
     * A live reader failure closes the current authorized capture instead of
     * escaping the HandlerThread and potentially terminating the application.
     * An obsolete reader callback cannot stop the replacement.
     */
    private fun failCurrentReader(source: ImageReader, error: Exception) {
        val failed = synchronized(frameLock) {
            val revoked = !stopped.get() && mailbox.revokeSource(source)
            if (revoked) frameLock.notifyAll()
            revoked
        }
        if (!failed) return
        // Return from the image callback before taking the lifecycle lock.
        // Concurrent stop may be closing the reader and awaiting its callback.
        val posted = workerHandler?.post {
            synchronized(lifecycleLock) {
                if (stopped.get() || imageReader !== source) return@synchronized
                android.util.Log.w(
                    "MobibotCapture",
                    "屏幕采集器失败，已停止采集：${error.javaClass.simpleName}",
                )
                stopCapture()
                stopSelf()
            }
        } ?: false
        if (!posted) stopSelf()
    }

    /**
     * Recreate the capture surface when Android rotates or changes the default display.
     * The virtual display is resized before the old ImageReader is released.
     */
    private fun refreshDisplayMetrics(): Unit = synchronized(lifecycleLock) {
        if (!isCaptureReady() || virtualDisplay == null) return@synchronized
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        (getSystemService(WINDOW_SERVICE) as WindowManager).defaultDisplay.getRealMetrics(metrics)
        if (
            metrics.widthPixels == captureWidth &&
            metrics.heightPixels == captureHeight &&
            metrics.densityDpi == captureDensityDpi
        ) return@synchronized
        if (!isSupportedCaptureDimensions(metrics.widthPixels, metrics.heightPixels)) {
            stopCapture()
            stopSelf()
            return@synchronized
        }

        val replacement = try {
            createImageReader(metrics.widthPixels, metrics.heightPixels)
        } catch (error: Exception) {
            android.util.Log.w("MobibotCapture", "无法创建换向采集器，已停止采集", error)
            stopCapture()
            stopSelf()
            return@synchronized
        }
        val previous = imageReader
        // Fence the old reader before resizing/rebinding the VirtualDisplay.
        // Its queued callbacks must not satisfy a request in the interval
        // between the display change and publication of the new dimensions.
        synchronized(frameLock) {
            check(!stopped.get()) { "屏幕采集已停止，拒绝切换采集器" }
            mailbox.setSource(replacement)
        }
        try {
            virtualDisplay?.resize(metrics.widthPixels, metrics.heightPixels, metrics.densityDpi)
            virtualDisplay?.setSurface(replacement.surface)
        } catch (error: Exception) {
            runCatching { replacement.setOnImageAvailableListener(null, null) }
            runCatching { replacement.close() }
            android.util.Log.w("MobibotCapture", "无法切换采集表面，已停止采集", error)
            stopCapture()
            stopSelf()
            return@synchronized
        }
        imageReader = replacement
        captureWidth = metrics.widthPixels
        captureHeight = metrics.heightPixels
        captureDensityDpi = metrics.densityDpi
        try {
            previous?.setOnImageAvailableListener(null, null)
        } catch (error: Exception) {
            android.util.Log.w("MobibotCapture", "旧采集器监听器释放失败", error)
        }
        try {
            previous?.close()
        } catch (error: Exception) {
            android.util.Log.w("MobibotCapture", "旧采集器关闭失败", error)
        }
    }

    private fun imageToPng(image: Image): ByteArray? {
        val plane = image.planes.firstOrNull() ?: return null
        val pixels = prepareCaptureBitmapPixels(
            image.width, image.height, plane.pixelStride, plane.rowStride, plane.buffer,
        ) ?: return null
        val paddedWidth = pixels.paddedWidth
        val bitmap = Bitmap.createBitmap(paddedWidth, image.height, Bitmap.Config.ARGB_8888)
        var cropped: Bitmap? = null
        return try {
            bitmap.copyPixelsFromBuffer(pixels.buffer)
            val outputBitmap = if (paddedWidth == image.width) {
                bitmap
            } else {
                Bitmap.createBitmap(bitmap, 0, 0, image.width, image.height)
            }
            cropped = outputBitmap
            ByteArrayOutputStream().use { output ->
                check(outputBitmap.compress(Bitmap.CompressFormat.PNG, 100, output)) {
                    "屏幕帧 PNG 编码失败"
                }
                output.toByteArray()
            }
        } finally {
            if (cropped != null && cropped !== bitmap) cropped.recycle()
            bitmap.recycle()
        }
    }

    fun capturePng(timeoutMs: Long = 2_000): ByteArray =
        captureFrame(FORMAT_PNG, timeoutMs)

    fun captureJpeg(timeoutMs: Long = 2_000, quality: Int = 72): ByteArray {
        require(quality in 30..95) { "JPEG quality 必须在 30 到 95 之间" }
        return captureFrame(FORMAT_JPEG, timeoutMs, quality)
    }

    private fun captureFrame(
        format: Int,
        timeoutMs: Long,
        jpegQuality: Int = 72,
    ): ByteArray = captureGate.withDeadline(timeoutMs) { deadline ->
        check(isCaptureReady()) { "屏幕采集未启动或授权已撤销" }
        synchronized(frameLock) {
            check(SystemClock.elapsedRealtime() < deadline) { "等待屏幕帧超时" }
            val request = mailbox.begin(format, jpegQuality)
            try {
                while (mailbox.frame(request) == null && !stopped.get() && mailbox.hasSource()) {
                    val remaining = deadline - SystemClock.elapsedRealtime()
                    if (remaining <= 0) break
                    try {
                        frameLock.wait(remaining)
                    } catch (interrupted: InterruptedException) {
                        throwCaptureWaitInterrupted(interrupted)
                    }
                }
                check(!stopped.get()) { "屏幕采集已停止或授权已撤销" }
                check(mailbox.hasSource()) { "屏幕采集器已失效，请重新申请屏幕采集授权" }
                check(SystemClock.elapsedRealtime() < deadline) {
                    "等待屏幕帧超时，请确认设备屏幕处于唤醒状态"
                }
                return@synchronized mailbox.frame(request)?.copyOf()
                    ?: throw IllegalStateException("等待屏幕帧超时，请确认设备屏幕处于唤醒状态")
            } finally {
                mailbox.end(request)
            }
        }
    }

    private fun imageToJpeg(image: Image, quality: Int): ByteArray? {
        val plane = image.planes.firstOrNull() ?: return null
        val pixels = prepareCaptureBitmapPixels(
            image.width, image.height, plane.pixelStride, plane.rowStride, plane.buffer,
        ) ?: return null
        val paddedWidth = pixels.paddedWidth
        val bitmap = Bitmap.createBitmap(paddedWidth, image.height, Bitmap.Config.ARGB_8888)
        var cropped: Bitmap? = null
        var resized: Bitmap? = null
        return try {
            bitmap.copyPixelsFromBuffer(pixels.buffer)
            val croppedBitmap = if (paddedWidth == image.width) bitmap
                else Bitmap.createBitmap(bitmap, 0, 0, image.width, image.height)
            cropped = croppedBitmap
            val dimensions = previewFrameDimensions(image.width, image.height)
                ?: return null
            val outputBitmap = if (
                dimensions.first == croppedBitmap.width &&
                dimensions.second == croppedBitmap.height
            ) {
                croppedBitmap
            } else {
                Bitmap.createScaledBitmap(
                    croppedBitmap,
                    dimensions.first,
                    dimensions.second,
                    true,
                ).also { resized = it }
            }
            ByteArrayOutputStream().use { output ->
                check(outputBitmap.compress(Bitmap.CompressFormat.JPEG, quality, output)) {
                    "屏幕帧 JPEG 编码失败"
                }
                output.toByteArray()
            }
        } finally {
            if (resized != null && resized !== cropped) resized?.recycle()
            if (cropped != null && cropped !== bitmap) cropped?.recycle()
            bitmap.recycle()
        }
    }

    private fun stopCapture(): Unit = synchronized(lifecycleLock) {
        if (!stopped.compareAndSet(false, true)) return@synchronized
        ready.set(false)
        // Invalidate only this service's publication before releasing resources.
        instance.clear(this)
        synchronized(frameLock) {
            mailbox.clear()
            frameLock.notifyAll()
        }

        // Detach ownership before running cleanup. Each resource gets an
        // independent release attempt, so one broken Android API call cannot
        // strand the remaining projection/reader/worker resources.
        val unregisterDisplayListener = displayListenerRegistered
        displayListenerRegistered = false
        val display = virtualDisplay
        virtualDisplay = null
        val reader = imageReader
        imageReader = null
        val activeProjection = projection
        projection = null
        val activeWorker = worker
        worker = null
        workerHandler = null

        val cleanupActions = buildList {
            if (unregisterDisplayListener) {
                add {
                    (getSystemService(Context.DISPLAY_SERVICE) as DisplayManager)
                        .unregisterDisplayListener(displayListener)
                }
            }
            add {
                display?.release()
                Unit
            }
            add {
                reader?.setOnImageAvailableListener(null, null)
                Unit
            }
            add {
                reader?.close()
                Unit
            }
            add {
                activeProjection?.stop()
                Unit
            }
            add {
                activeWorker?.quitSafely()
                Unit
            }
        }
        runCaptureCleanup(cleanupActions) { error ->
            android.util.Log.w("MobibotCapture", "释放屏幕采集资源失败", error)
        }
    }

    override fun onDestroy() {
        stopCapture()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        private const val CHANNEL_ID = "mobibot_screen_capture"
        private const val NOTIFICATION_ID = 7301
        private const val FORMAT_PNG = 0
        private const val FORMAT_JPEG = 1
        const val EXTRA_RESULT_CODE = "mobibot.media_projection.result_code"
        const val EXTRA_RESULT_DATA = "mobibot.media_projection.result_data"

        private val instance = CaptureServiceOwner<MediaProjectionCaptureService>()

        fun start(context: Context, resultCode: Int, data: Intent) {
            val intent = Intent(context, MediaProjectionCaptureService::class.java).apply {
                putExtra(EXTRA_RESULT_CODE, resultCode)
                putExtra(EXTRA_RESULT_DATA, data)
            }
            if (Build.VERSION.SDK_INT >= 26) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun current(): MediaProjectionCaptureService =
            instance.get()?.takeIf { it.isCaptureReady() }
                ?: throw IllegalStateException("请先通过系统投屏授权启动屏幕采集")

        fun isRunning(): Boolean = instance.get()?.isCaptureReady() == true

        fun stop(context: Context) {
            context.stopService(Intent(context, MediaProjectionCaptureService::class.java))
        }
    }
}
