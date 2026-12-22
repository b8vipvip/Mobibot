package com.mobibot.android

import android.app.Activity
import android.media.projection.MediaProjectionManager
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.mobibot.android.accessibility.MobibotAccessibilityService
import com.mobibot.android.capture.MediaProjectionCaptureService
import com.mobibot.android.runtime.PythonTaskCoordinator

class MainActivity : Activity() {
    private val mainHandler = Handler(Looper.getMainLooper())
    @Volatile
    private var activityDestroyed = false
    private lateinit var coordinator: PythonTaskCoordinator
    private lateinit var status: TextView
    private lateinit var accessibilityStatus: TextView
    private lateinit var runtimeButton: Button
    private lateinit var deviceButton: Button
    private lateinit var capturePermissionButton: Button
    private lateinit var screenshotTestButton: Button
    private lateinit var captureStopButton: Button
    private lateinit var runButton: Button
    private lateinit var cancelButton: Button

    private fun postUi(action: () -> Unit) {
        mainHandler.post {
            if (!activityDestroyed && !isFinishing) {
                action()
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        coordinator = PythonTaskCoordinator(applicationContext)

        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 40, 32, 24)
        }
        val heading = TextView(this).apply {
            text = "Mobibot Android Runtime"
            textSize = 22f
        }
        status = TextView(this).apply {
            text = "等待检测 Python 运行时"
            textSize = 14f
            setPadding(0, 24, 0, 24)
        }
        accessibilityStatus = TextView(this).apply {
            text = "无障碍服务：尚未连接"
            textSize = 14f
            setPadding(0, 8, 0, 8)
        }
        val accessibilityButton = Button(this).apply {
            text = "开启无障碍服务"
            setOnClickListener {
                startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
        }
        runtimeButton = Button(this).apply {
            text = "检测 Python 运行时"
            setOnClickListener {
                isEnabled = false
                status.text = "正在启动嵌入式 Python……"
                coordinator.inspectRuntime(
                    onResult = { result ->
                        postUi {
                            status.text = "Python 运行时正常：\n$result"
                            runtimeButton.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "Python 启动失败：${error.message}"
                            runtimeButton.isEnabled = true
                        }
                    },
                )
            }
        }
        deviceButton = Button(this).apply {
            text = "连接 Android 原生设备"
            setOnClickListener {
                isEnabled = false
                status.text = "正在通过 Python Phone 检查 Android 原生设备……"
                coordinator.inspectAndroidDevice(
                    onResult = { result ->
                        postUi {
                            status.text = "Android 原生设备已连接：\n$result"
                            deviceButton.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "Android 设备连接失败：${error.message}"
                            deviceButton.isEnabled = true
                        }
                    },
                )
            }
        }
        capturePermissionButton = Button(this).apply {
            text = "申请屏幕采集授权"
            setOnClickListener {
                if (MediaProjectionCaptureService.isRunning()) {
                    status.text = "屏幕采集已经运行，无需重复授权"
                } else {
                    val manager = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                    startActivityForResult(manager.createScreenCaptureIntent(), REQUEST_SCREEN_CAPTURE)
                }
            }
        }
        screenshotTestButton = Button(this).apply {
            text = "测试屏幕截图"
            setOnClickListener {
                isEnabled = false
                status.text = "正在通过 Python Phone 获取屏幕 PNG……"
                coordinator.captureScreen(
                    onResult = { result ->
                        postUi {
                            status.text = "屏幕截图成功：\n$result"
                            screenshotTestButton.isEnabled = true
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "屏幕截图失败：${error.message}"
                            screenshotTestButton.isEnabled = true
                        }
                    },
                )
            }
        }
        captureStopButton = Button(this).apply {
            text = "停止屏幕采集"
            setOnClickListener {
                MediaProjectionCaptureService.stop(applicationContext)
                status.text = "已请求停止屏幕采集，系统投屏授权将随服务释放"
            }
        }
        runButton = Button(this).apply {
            text = "运行 10 步任务"
            setOnClickListener {
                isEnabled = false
                runtimeButton.isEnabled = false
                cancelButton.isEnabled = true
                status.text = "正在执行 Python 任务……"
                coordinator.runProbe(
                    steps = 10,
                    onProgress = { event ->
                        postUi { status.text = "Python 任务进度：\n$event" }
                    },
                    onCompleted = { result ->
                        postUi {
                            status.text = "Python 任务结束：\n$result"
                            runButton.isEnabled = true
                            runtimeButton.isEnabled = true
                            cancelButton.isEnabled = false
                        }
                    },
                    onError = { error ->
                        postUi {
                            status.text = "Python 任务失败：${error.message}"
                            runButton.isEnabled = true
                            runtimeButton.isEnabled = true
                            cancelButton.isEnabled = false
                        }
                    },
                )
            }
        }
        cancelButton = Button(this).apply {
            text = "取消任务"
            isEnabled = false
            setOnClickListener {
                coordinator.cancelActive()
                status.text = "已发送取消请求，等待 Python 安全检查点……"
                isEnabled = false
            }
        }

        content.addView(heading)
        content.addView(status)
        content.addView(accessibilityStatus)
        content.addView(accessibilityButton)
        content.addView(runtimeButton)
        content.addView(deviceButton)
        content.addView(capturePermissionButton)
        content.addView(screenshotTestButton)
        content.addView(captureStopButton)
        content.addView(runButton)
        content.addView(cancelButton)
        val scroll = ScrollView(this).apply {
            addView(
                content,
                ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                ),
            )
        }
        setContentView(scroll)
    }

    @Deprecated("使用系统 MediaProjection 授权流程")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQUEST_SCREEN_CAPTURE) return
        if (resultCode == RESULT_OK && data != null) {
            try {
                MediaProjectionCaptureService.start(applicationContext, resultCode, data)
                status.text = "屏幕采集已授权，正在启动前台采集服务……"
            } catch (error: Throwable) {
                status.text = "启动屏幕采集失败：${error.message}"
            }
        } else {
            status.text = "用户取消了屏幕采集授权"
        }
    }

    override fun onResume() {
        super.onResume()
        if (::accessibilityStatus.isInitialized) {
            accessibilityStatus.text = if (MobibotAccessibilityService.isConnected()) {
                "无障碍服务：已连接"
            } else {
                "无障碍服务：未连接，请在系统设置中主动授权"
            }
            capturePermissionButton.text = if (MediaProjectionCaptureService.isRunning()) {
                "屏幕采集已授权"
            } else {
                "申请屏幕采集授权"
            }
        }
    }

    override fun onDestroy() {
        activityDestroyed = true
        coordinator.shutdown()
        super.onDestroy()
    }

    companion object {
        private const val REQUEST_SCREEN_CAPTURE = 7402
    }
}
