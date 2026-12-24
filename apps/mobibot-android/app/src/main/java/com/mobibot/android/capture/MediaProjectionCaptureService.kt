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
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * Bound screen capture dimensions before allocating an ImageReader or Bitmap.
 * The limit matches Android vision decoding (16 Mi pixels).
 */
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
    val requiredBytes = rowStride.toLong() * imageHeight.toLong()
    if (requiredBytes > bufferRemaining.toLong()) return null
    val paddedWidth = rowStride / pixelStride
    if (paddedWidth < imageWidth) return null
    if (paddedWidth.toLong() * imageHeight.toLong() > 16_777_216L) return null
    return paddedWidth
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
    private val captureRequested = AtomicBoolean(false)
    private val captureFormat = AtomicInteger(FORMAT_PNG)
    private val captureQuality = AtomicInteger(72)
    private val captureMutex = Any()
    private val frameLock = java.lang.Object()

    @Volatile
    private var latestPng: ByteArray? = null
    @Volatile
    private var latestJpeg: ByteArray? = null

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
        instance = this
        createNotificationChannel()
        startForegroundCompat()
        worker = HandlerThread("MobibotScreenCapture").also { it.start() }
        workerHandler = Handler(worker!!.looper)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (projection != null) return START_NOT_STICKY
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
        if (data == null) {
            stopSelf(startId)
            return START_NOT_STICKY
        }
        try {
            startProjection(resultCode, data)
        } catch (error: Throwable) {
            stopSelf(startId)
            throw error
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

    private fun startProjection(resultCode: Int, data: Intent) {
        check(projection == null) { "屏幕采集已经启动" }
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
    }

    private fun createImageReader(width: Int, height: Int): ImageReader {
        val reader = ImageReader.newInstance(
            width,
            height,
            android.graphics.PixelFormat.RGBA_8888,
            2,
        )
        reader.setOnImageAvailableListener({ source ->
            val frame = source.acquireLatestImage() ?: return@setOnImageAvailableListener
            frame.use { image ->
                if (!captureRequested.get()) return@use
                // ImageReader can still deliver a queued frame from the old
                // surface while a display rotation is being applied.
                if (!isCurrentCaptureFrame(
                    image.width,
                    image.height,
                    captureWidth,
                    captureHeight,
                )) return@use
                val format = captureFormat.get()
                val frameBytes = (if (format == FORMAT_JPEG) {
                    imageToJpeg(image, captureQuality.get())
                } else {
                    imageToPng(image)
                }) ?: return@use
                synchronized(frameLock) {
                    if (captureRequested.compareAndSet(true, false)) {
                        if (format == FORMAT_JPEG) latestJpeg = frameBytes else latestPng = frameBytes
                        frameLock.notifyAll()
                    }
                }
            }
        }, workerHandler)
        return reader
    }

    /**
     * Recreate the capture surface when Android rotates or changes the default display.
     * The virtual display is resized before the old ImageReader is released.
     */
    private fun refreshDisplayMetrics() {
        if (stopped.get() || virtualDisplay == null) return
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        (getSystemService(WINDOW_SERVICE) as WindowManager).defaultDisplay.getRealMetrics(metrics)
        if (
            metrics.widthPixels == captureWidth &&
            metrics.heightPixels == captureHeight &&
            metrics.densityDpi == captureDensityDpi
        ) return
        if (!isSupportedCaptureDimensions(metrics.widthPixels, metrics.heightPixels)) {
            stopCapture()
            stopSelf()
            return
        }

        val replacement = createImageReader(metrics.widthPixels, metrics.heightPixels)
        val previous = imageReader
        virtualDisplay?.resize(metrics.widthPixels, metrics.heightPixels, metrics.densityDpi)
        virtualDisplay?.setSurface(replacement.surface)
        imageReader = replacement
        captureWidth = metrics.widthPixels
        captureHeight = metrics.heightPixels
        captureDensityDpi = metrics.densityDpi
        synchronized(frameLock) {
            latestPng = null
            latestJpeg = null
        }
        previous?.setOnImageAvailableListener(null, null)
        previous?.close()
    }

    private fun imageToPng(image: Image): ByteArray? {
        val plane = image.planes.firstOrNull() ?: return null
        val paddedWidth = capturePaddedBitmapWidth(
            image.width,
            image.height,
            plane.pixelStride,
            plane.rowStride,
            plane.buffer.remaining(),
        ) ?: return null
        val bitmap = Bitmap.createBitmap(paddedWidth, image.height, Bitmap.Config.ARGB_8888)
        var cropped: Bitmap? = null
        return try {
            bitmap.copyPixelsFromBuffer(plane.buffer)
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
    ): ByteArray = synchronized(captureMutex) {
        check(!stopped.get() && projection != null) { "屏幕采集未启动或授权已撤销" }
        synchronized(frameLock) {
            latestPng = null
            latestJpeg = null
            captureFormat.set(format)
            captureQuality.set(jpegQuality)
            captureRequested.set(true)
            try {
                val deadline = SystemClock.elapsedRealtime() + timeoutMs
                while (
                    (if (format == FORMAT_JPEG) latestJpeg else latestPng) == null &&
                    !stopped.get()
                ) {
                    val remaining = deadline - SystemClock.elapsedRealtime()
                    if (remaining <= 0) break
                    frameLock.wait(remaining)
                }
                check(!stopped.get()) { "屏幕采集已停止或授权已撤销" }
                val frame = if (format == FORMAT_JPEG) latestJpeg else latestPng
                return@synchronized frame?.copyOf()
                    ?: throw IllegalStateException("等待屏幕帧超时，请确认设备屏幕处于唤醒状态")
            } finally {
                captureRequested.set(false)
            }
        }
    }

    private fun imageToJpeg(image: Image, quality: Int): ByteArray? {
        val plane = image.planes.firstOrNull() ?: return null
        val paddedWidth = capturePaddedBitmapWidth(
            image.width,
            image.height,
            plane.pixelStride,
            plane.rowStride,
            plane.buffer.remaining(),
        ) ?: return null
        val bitmap = Bitmap.createBitmap(paddedWidth, image.height, Bitmap.Config.ARGB_8888)
        var cropped: Bitmap? = null
        var resized: Bitmap? = null
        return try {
            bitmap.copyPixelsFromBuffer(plane.buffer)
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

    private fun stopCapture() {
        if (!stopped.compareAndSet(false, true)) return
        if (displayListenerRegistered) {
            (getSystemService(Context.DISPLAY_SERVICE) as DisplayManager)
                .unregisterDisplayListener(displayListener)
            displayListenerRegistered = false
        }
        virtualDisplay?.release()
        virtualDisplay = null
        imageReader?.setOnImageAvailableListener(null, null)
        imageReader?.close()
        imageReader = null
        projection?.stop()
        projection = null
        captureRequested.set(false)
        synchronized(frameLock) {
            latestPng = null
            latestJpeg = null
            frameLock.notifyAll()
        }
        worker?.quitSafely()
        worker = null
        workerHandler = null
        instance = null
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

        @Volatile
        private var instance: MediaProjectionCaptureService? = null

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
            instance ?: throw IllegalStateException("请先通过系统投屏授权启动屏幕采集")

        fun isRunning(): Boolean = instance != null

        fun stop(context: Context) {
            context.stopService(Intent(context, MediaProjectionCaptureService::class.java))
        }
    }
}
